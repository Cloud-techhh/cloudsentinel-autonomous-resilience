"""Read one page from the live telemetry partition after separate deployment approval."""
import argparse
import json
import time
import boto3
from control_plane.telemetry.discovery import ACCOUNT,CLUSTER,REGION
from control_plane.telemetry.incidents import Journal


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("view",choices=["state","event"])
    args.add_argument("--cursor")
    options=args.parse_args()
    session=boto3.Session(region_name=REGION)
    if session.client("sts").get_caller_identity()["Account"]!=ACCOUNT:
        raise PermissionError("wrong account")
    table=session.resource("dynamodb").Table(CLUSTER+"-monitor-incidents")
    print(json.dumps(Journal(table,"live").page(options.view,int(time.time()),options.cursor),allow_nan=False))
