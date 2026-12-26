"""Offline replay experiment using the original confirmed PostgreSQL ledger."""
import json
import sqlite3
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Key
from moto import mock_aws
from control_plane.recovery.postgres import checksum


def replay(connection, table, watermark, expected):
    rows = []
    options = dict(KeyConditionExpression=Key('seq').lte(watermark) & Key('stream').eq('dr'),
                   ConsistentRead=True, Limit=5)
    while True:
        page = table.query(**options)
        rows.extend(tuple(int(item[k]) for k in ('seq', 'ts', 'amount')) for item in page['Items'])
        if 'LastEvaluatedKey' not in page:
            break
        options['ExclusiveStartKey'] = page['LastEvaluatedKey']
    if len(rows) != watermark or checksum(rows) != expected:
        raise ValueError('incomplete or conflicting ledger')
    before = connection.total_changes
    with connection:
        connection.executemany('INSERT INTO transfers VALUES (?,?,?) ON CONFLICT(id) DO NOTHING', rows)
        if connection.execute('SELECT * FROM transfers ORDER BY id').fetchall() != rows:
            raise ValueError('database conflict')
    return connection.total_changes - before


@mock_aws
def evaluate():
    fixture = Path('reports/dr/csdr-3388118f7c4b')
    result = json.loads((fixture/'result.json').read_text())
    high = result['original']['rows']
    digest = result['original']['actualSHA256']
    rows = [json.loads(line)['row'] for line in (fixture/'ledger.jsonl').read_text().splitlines()][:high]
    table = boto3.resource('dynamodb', region_name='ap-south-1').create_table(
        TableName='offline-ledger', BillingMode='PAY_PER_REQUEST',
        KeySchema=[dict(AttributeName='stream', KeyType='HASH'), dict(AttributeName='seq', KeyType='RANGE')],
        AttributeDefinitions=[dict(AttributeName='stream', AttributeType='S'), dict(AttributeName='seq', AttributeType='N')])
    for seq, ts, amount in rows:
        table.put_item(Item=dict(stream='dr', seq=seq, ts=ts, amount=amount),
                       ConditionExpression='attribute_not_exists(seq)')
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE transfers(id INTEGER PRIMARY KEY, ts INTEGER, amount INTEGER)')
    point = result['point']['count']
    db.executemany('INSERT INTO transfers VALUES (?,?,?)', rows[:point])
    db.commit()
    added = replay(db, table, high, digest)
    repeated = replay(db, table, high, digest)
    assert added == high-point and repeated == 0
    db.execute('UPDATE transfers SET amount=0 WHERE id=1')
    db.commit()
    for failure in ['database conflict', 'incomplete or conflicting ledger']:
        try:
            replay(db, table, high, digest)
        except ValueError as error:
            assert str(error) == failure
        else:
            raise AssertionError(failure)
        table.delete_item(Key=dict(stream='dr', seq=2))
    return dict(mode='Moto + SQLite, local PostgreSQL fixture', acknowledged=high, restored=point,
                replayed=added, secondReplay=repeated, matchedSHA256=digest, gapRejected=True,
                conflictRejected=True, unexplainedLoss=high-point-added)


if __name__ == '__main__':
    print(json.dumps(evaluate(), indent=2))
