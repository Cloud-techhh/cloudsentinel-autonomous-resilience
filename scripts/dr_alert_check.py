"""Explicit post-deployment probe. No automatic execution or email subscriptions."""
import hashlib
import json
import secrets
from control_plane.recovery.dr_watchdog import TOPIC


def probe(sns, sqs, queue):
    info=sqs.get_queue_attributes(QueueUrl=queue,AttributeNames=['QueueArn','SqsManagedSseEnabled'])['Attributes']
    expected=TOPIC.replace(':sns:',':sqs:').replace('cloudsentinel-dr-cleanup','cloudsentinel-dev-dr-alerts')
    if info['QueueArn']!=expected or info.get('SqsManagedSseEnabled','').lower()!='true':
        raise ValueError('unexpected queue')
    if not sns.get_topic_attributes(TopicArn=TOPIC)['Attributes'].get('KmsMasterKeyId'):
        raise ValueError('unencrypted topic')
    subscriptions=sns.list_subscriptions_by_topic(TopicArn=TOPIC)
    if subscriptions.get('NextToken') or [(s['Protocol'],s['Endpoint']) for s in subscriptions['Subscriptions']]!=[('sqs',expected)]:
        raise ValueError('unexpected subscriber')
    body=json.dumps(dict(kind='dr-delivery-check',nonce=secrets.token_hex(32)),sort_keys=True)
    digest=hashlib.sha256(body.encode()).hexdigest()
    mid=sns.publish(TopicArn=TOPIC,Message=body)['MessageId']
    for _ in range(3):
        page=sqs.receive_message(QueueUrl=queue,MaxNumberOfMessages=10,WaitTimeSeconds=5,VisibilityTimeout=20)
        for record in page.get('Messages',[]):
            envelope=json.loads(record['Body'])
            if envelope.get('MessageId')!=mid:
                continue
            if (envelope.get('TopicArn')!=TOPIC or envelope.get('Type')!='Notification'
                    or hashlib.sha256(envelope['Message'].encode()).hexdigest()!=digest):
                raise ValueError('alert integrity failure')
            sqs.delete_message(QueueUrl=queue,ReceiptHandle=record['ReceiptHandle'])
            return dict(messageId=mid,sha256=digest)
    raise TimeoutError('notification missing')
