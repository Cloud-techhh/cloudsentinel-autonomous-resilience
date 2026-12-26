"""Read-only live snapshot. No DynamoDB writes, events or assessment calls."""
import json
import time
import boto3
from control_plane.telemetry.discovery import ACCOUNT,REGION
from control_plane.telemetry.monitor import local_scrape,read_cloud


def snapshot(session):
    if session.region_name!=REGION or session.client("sts").get_caller_identity()["Arn"]!=f"arn:aws:iam::{ACCOUNT}:user/cloudsentinel-admin":
        raise PermissionError("unexpected AWS session")
    now=int(time.time())
    result=read_cloud(session,now//300*300)
    result["localProbe"]=local_scrape(now)
    result["retrievedAt"]=int(time.time())
    return result


if __name__=="__main__":
    print(json.dumps(snapshot(boto3.Session(profile_name="cloudsentinel-admin",region_name=REGION)),
                     allow_nan=False,indent=2))
