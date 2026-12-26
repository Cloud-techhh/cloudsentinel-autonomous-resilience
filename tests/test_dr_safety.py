import json
import unittest
from unittest.mock import Mock,patch
import boto3
from moto import mock_aws
from control_plane.recovery import dr_watchdog as w
from scripts.dr_alert_check import probe


class Safety(unittest.TestCase):
    def test_expiry_and_stop(self):
        ec=Mock()
        options=w.temporary_rule('csdr-example',100,110,'writer','10.20.1.10')
        self.assertEqual(options['IpPermissions'][0]['IpRanges'][0]['CidrIp'],'10.20.1.10/32')
        rule=dict(GroupId='sg-test',SecurityGroupRuleId='sgr-test',Description='csdr-example-writer',
                  Tags=options['TagSpecifications'][0]['Tags'],IsEgress=False)
        rules=[rule,dict(rule,Description='unrelated'),dict(rule,Tags=[])]
        ec.get_paginator.return_value.paginate.return_value=[dict(SecurityGroupRules=rules)]
        def tick(now,stop=False):
            w.revoke(ec,'csdr-example',100,now,{'writer':'sg-test'},stop)
        tick(999)
        ec.revoke_security_group_ingress.assert_not_called()
        tick(1000)
        ec.revoke_security_group_ingress.assert_called_once_with(GroupId='sg-test',SecurityGroupRuleIds=['sgr-test'])
        ec.reset_mock()
        tick(200,True)
        ec.revoke_security_group_ingress.assert_called_once()
        with self.assertRaises(ValueError):
            w.temporary_rule('csdr-example',100,1000,'writer','10.20.1.10')
        with self.assertRaises(ValueError):
            w.temporary_rule('csdr-example',100,120,'writer','8.8.8.8')

    @mock_aws
    def test_delivery(self):
        with patch.dict('os.environ',MOTO_ACCOUNT_ID=w.ACCOUNT):
            sns=boto3.client('sns',region_name=w.REGION)
            sqs=boto3.client('sqs',region_name=w.REGION)
            sns.create_topic(Name='cloudsentinel-dr-cleanup',Attributes={'KmsMasterKeyId':'alias/test'})
            url=sqs.create_queue(QueueName='cloudsentinel-dev-dr-alerts',Attributes={'SqsManagedSseEnabled':'true'})['QueueUrl']
            arn=sqs.get_queue_attributes(QueueUrl=url,AttributeNames=['QueueArn'])['Attributes']['QueueArn']
            sns.subscribe(TopicArn=w.TOPIC,Protocol='sqs',Endpoint=arn)
            self.assertEqual(len(probe(sns,sqs,url)['sha256']),64)
            self.assertFalse(sqs.receive_message(QueueUrl=url).get('Messages'))

    def test_corruption_and_delivery_failure(self):
        sns,sqs=Mock(),Mock()
        arn='arn:aws:sqs:ap-south-1:000000000000:cloudsentinel-dev-dr-alerts'
        sqs.get_queue_attributes.return_value=dict(Attributes=dict(QueueArn=arn,SqsManagedSseEnabled='true'))
        sns.get_topic_attributes.return_value=dict(Attributes=dict(KmsMasterKeyId='test'))
        sns.list_subscriptions_by_topic.return_value=dict(Subscriptions=[dict(Protocol='sqs',Endpoint=arn)])
        sns.publish.return_value=dict(MessageId='id')
        sqs.receive_message.return_value=dict(Messages=[dict(Body=json.dumps(dict(MessageId='id',
            Type='Notification',TopicArn=w.TOPIC,Message='modified')))])
        with self.assertRaisesRegex(ValueError,'integrity'):
            probe(sns,sqs,'queue')
        sqs.receive_message.return_value={}
        with self.assertRaises(TimeoutError):
            probe(sns,sqs,'queue')
        sqs.delete_message.assert_not_called()

    @patch('scripts.dr_private_access.time.time',return_value=110)
    def test_private_access_exception_cleanup(self,clock):
        from scripts.dr_private_access import private_window
        session=Mock(region_name=w.REGION)
        client=session.client.return_value
        client.get_caller_identity.return_value={'Account':w.ACCOUNT}
        client.get_function_configuration.return_value=dict(State='Active',FunctionArn='watch',
            FunctionName='watch',Environment=dict(Variables=dict(WRITER_GROUP='sg-test',DRILL_ID='csdr-test',DRILL_STARTED='100')))
        client.describe_rule.return_value=dict(State='ENABLED')
        client.list_targets_by_rule.return_value=dict(Targets=[dict(Arn='watch')])
        client.describe_db_instances.return_value=dict(DBInstances=[dict(DBInstanceIdentifier='cloudsentinel-dev-dr-postgres',
            Endpoint=dict(Address='db.internal'),PubliclyAccessible=False,StorageEncrypted=True,
            DBInstanceStatus='available',VpcSecurityGroups=[dict(VpcSecurityGroupId='sg-test')])])
        client.describe_security_groups.return_value=dict(SecurityGroups=[dict(IpPermissions=[],VpcId='vpc-00000000000000006')])
        client.authorize_security_group_ingress.return_value=dict(SecurityGroupRules=[dict(SecurityGroupRuleId='sgr-test')])
        session.resource.return_value.Table.return_value.get_item.return_value={}
        pod=dict(metadata=dict(namespace='cloudsentinel-dr',name='csdr-writer'),
                 spec=dict(serviceAccountName='csdr-writer',activeDeadlineSeconds=800),
                 status=dict(podIP='10.20.1.10',phase='Running'))
        with self.assertRaises(TimeoutError):
            with private_window(session,'writer',pod,'10.20.1.10') as access:
                self.assertEqual(access['sslmode'],'verify-full')
                raise TimeoutError()
        client.revoke_security_group_ingress.assert_called_once_with(GroupId='sg-test',SecurityGroupRuleIds=['sgr-test'])

    @mock_aws
    def test_poison_message_dead_letter(self):
        sqs=boto3.client('sqs',region_name=w.REGION)
        dead=sqs.create_queue(QueueName='dead')['QueueUrl']
        arn=sqs.get_queue_attributes(QueueUrl=dead,AttributeNames=['QueueArn'])['Attributes']['QueueArn']
        main=sqs.create_queue(QueueName='alerts',Attributes={'RedrivePolicy':json.dumps(
            dict(deadLetterTargetArn=arn,maxReceiveCount=5))})['QueueUrl']
        sqs.send_message(QueueUrl=main,MessageBody='bad')
        for _ in range(6):
            sqs.receive_message(QueueUrl=main,VisibilityTimeout=0)
        self.assertEqual(sqs.receive_message(QueueUrl=dead)['Messages'][0]['Body'],'bad')
