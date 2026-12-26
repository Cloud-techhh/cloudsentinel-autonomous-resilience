"""Post-recovery Lambda. Only the dedicated reports table is writable."""
import json
import os
import time
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key, Attr

from .advisor import run
from .providers import configured


def handler(event, context):
    db = boto3.resource("dynamodb")
    claims = db.Table(os.environ["CLAIMS"])
    reports = db.Table(os.environ["REPORTS"])
    key = event["incidentId"]
    now = int(time.time())

    def read(slot):
        return claims.get_item(Key={"incidentId":key,"eventTimestamp":slot},
                               ConsistentRead=True)["Item"]

    claim, saved = read("claim"), read("result")
    if claim["owner"] != event["execution"] or min(claim["expiresAt"],saved["expiresAt"]) <= now:
        raise ValueError("unrelated or expired execution")
    record = saved["result"]
    if record["detail"] != claim["detail"] or record["detail"]["incidentId"] != key:
        raise ValueError("unrelated evidence")
    try:
        reports.put_item(Item=dict(incidentId=key, expiresAt=now+30*86400, createdAt=now,
                                   execution=event["execution"], phase="started"),
                         ConditionExpression="attribute_not_exists(incidentId)")
    except reports.meta.client.exceptions.ConditionalCheckFailedException:
        return {"status":"duplicate"}
    detail = record["detail"]
    group = "#".join(detail[k] for k in ("workload","provider","signal"))
    page = claims.query(IndexName="prior-results",
                        KeyConditionExpression=Key("correlationKey").eq(group) &
                                               Key("failureAt").lt(detail["failureAt"]),
                        ScanIndexForward=False, Limit=8,
                        FilterExpression=Attr("expiresAt").gt(now),
                        ProjectionExpression="#r", ExpressionAttributeNames={"#r":"result"})
    providers = []
    invalid = False
    if os.environ.get("ENABLE_INFERENCE") == "true" and record["status"] in ("passed","failed"):
        try:
            providers = configured()
        except ValueError:
            invalid = True
    remaining = (lambda: context.get_remaining_time_in_millis()/1000) if context else None
    report = run(providers, record, [r["result"] for r in page["Items"]], remaining)
    if invalid:
        report["reason"] = "configuration"
    report["historyTruncated"] = bool(page.get("LastEvaluatedKey"))
    reports.update_item(Key={"incidentId":key}, UpdateExpression="SET report = :r, phase = :done",
                        ExpressionAttributeValues={":r":json.loads(json.dumps(report),parse_float=Decimal),
                                                   ":done":"complete"})
    print(json.dumps(dict(status=report["status"],usage=report["usage"])))
    return {"status":report["status"]}
