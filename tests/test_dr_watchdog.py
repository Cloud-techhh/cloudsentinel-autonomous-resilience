import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from botocore.exceptions import ClientError
from control_plane.recovery import dr_watchdog as w


class Watchdog(unittest.TestCase):
    def setUp(self):
        self.rds, self.alert = Mock(), Mock()
        self.manifest = dict(run='csdr-fixture',started=100,resourceId='db-123')
        self.db = dict(DBInstanceIdentifier=w.TARGET,DBInstanceArn=w.ARN,DbiResourceId='db-123',
                       InstanceCreateTime=datetime.fromtimestamp(110,timezone.utc),
                       TagList=[dict(Key=k,Value=v) for k,v in dict(DrillId='csdr-fixture',
                           Project='CloudSentinel',Temporary='true',ExpiresAt='7300').items()],
                       DBInstanceStatus='available',DeletionProtection=False)
        self.rds.describe_db_instances.return_value={'DBInstances':[self.db]}

    def tick(self,age=5400,stop=False):
        return w.check(self.rds,self.manifest,100+age,self.alert,stop)

    def test_deadlines(self):
        self.assertEqual(self.tick(5399),'armed')
        self.rds.describe_db_instances.assert_not_called()
        self.assertEqual(self.tick(),'delete-requested')
        self.rds.delete_db_instance.assert_called_once_with(DBInstanceIdentifier=w.TARGET,
            SkipFinalSnapshot=True,DeleteAutomatedBackups=True)
        self.db['DBInstanceStatus']='deleting'
        self.assertEqual(self.tick(6300),'deleting')
        self.alert.assert_called_with('cleanup-overdue')
        self.tick(7200)
        self.alert.assert_called_with('deadline-breached')
        self.rds.delete_db_instance.assert_called_once()

    def test_unowned(self):
        for field,value in [('DBInstanceIdentifier','cloudsentinel-dev-dr-postgres'),
                            ('DBInstanceArn','foreign'),('DbiResourceId','db-other'),
                            ('TagList',[]),('DeletionProtection',True)]:
            with patch.dict(self.db,{field:value}):
                self.assertEqual(self.tick(),'quarantined')
        self.rds.delete_db_instance.assert_not_called()

    def test_late_restore_and_retry(self):
        self.rds.describe_db_instances.side_effect=ClientError({'Error':{'Code':'DBInstanceNotFound'}},'DescribeDBInstances')
        self.assertEqual(self.tick(),'absent')
        self.rds.describe_db_instances.side_effect=None
        self.db['DBInstanceStatus']='creating'
        self.assertEqual(self.tick(),'retry')
        self.db['DBInstanceStatus']='available'
        self.assertEqual(self.tick(5460),'delete-requested')

    def test_stop(self):
        self.assertEqual(self.tick(45,True),'delete-requested')

    @patch.dict(w.os.environ,DRILL_ID='csdr-fixture',DRILL_STARTED='100')
    @patch.object(w.boto3,'resource')
    @patch.object(w.boto3,'client')
    def test_failure_alert(self,client,resource):
        resource.return_value.Table.return_value.get_item.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            w.handler({'target':'primary'},None)
        client.return_value.publish.assert_called_once()
        self.assertIn('cleanup-error',client.return_value.publish.call_args.kwargs['Message'])

    @patch.dict(w.os.environ,DRILL_ID='csdr-fixture',DRILL_STARTED='100')
    @patch.object(w.boto3,'resource')
    @patch.object(w.boto3,'client')
    def test_alert_outage_does_not_block_cleanup(self,client,resource):
        client.side_effect=iter([self.sns(),self.rds])
        resource.return_value.Table.return_value.get_item.return_value={'Item':{'resourceId':'db-123'}}
        with self.assertRaises(TimeoutError):
            w.handler({},None)
        self.rds.delete_db_instance.assert_called_once()

    def sns(self):
        sns=Mock()
        sns.publish.side_effect=TimeoutError
        return sns

    def test_forged_tags_and_receipt(self):
        for tag in self.db['TagList']:
            with patch.dict(tag,Value='forged'):
                self.assertEqual(self.tick(),'quarantined')
        with patch.dict(self.manifest,resourceId=None):
            self.assertEqual(self.tick(),'quarantined')
        self.rds.delete_db_instance.assert_not_called()

    @patch.dict(w.os.environ,DRILL_ID='csdr-fixture',DRILL_STARTED='100')
    @patch.object(w.time,'time',return_value=5500)
    @patch.object(w.boto3,'resource')
    @patch.object(w.boto3,'client')
    def test_duplicate_cleanup_without_workflow(self,client,resource,clock):
        client.side_effect=lambda name,**kw: {'rds':self.rds,'sns':Mock()}[name]
        resource.return_value.Table.return_value.get_item.return_value={'Item':{'resourceId':'db-123'}}
        self.assertEqual(w.handler({},None),'delete-requested')
        self.db['DBInstanceStatus']='deleting'
        self.assertEqual(w.handler({},None),'deleting')
        self.rds.delete_db_instance.assert_called_once()

    def test_concurrent_tick_lease(self):
        self.assertEqual(w.check(self.rds,self.manifest,5500,self.alert,claim=lambda:False),'retry-pending')
        self.rds.delete_db_instance.assert_not_called()
