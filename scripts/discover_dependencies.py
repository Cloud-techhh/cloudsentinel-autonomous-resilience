"""One read-only collection. No publication, recovery or paid inference."""
import json
import time
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError,ClientError

from control_plane.telemetry.discovery import inventory,APP,REGION
from control_plane.telemetry.prediction import cloudwatch,prometheus,predict,risk
from control_plane.telemetry.warnings import Snapshots,event_entry
from control_plane.telemetry.prevention import advise


def collect(session,folder,now,local_ai=False):
    folder.mkdir(parents=True,exist_ok=True)
    g=inventory(session)
    db=Snapshots(str(folder/"observations.sqlite"))
    # Simulation outcomes are isolated from measured infrastructure risk.
    risks=[]
    def series(node,metric,step,load):
        try:
            samples=load()
        except (ClientError,BotoCoreError,OSError,ValueError,KeyError) as error:
            samples=[]
            g.gaps.append(metric+": "+type(error).__name__)
        observation=predict(samples,now,step)
        record=risk(g,node,observation,[])
        record.update(evidenceType="live",metric=metric,samples=len(samples),latest=samples[-1] if samples and observation["state"]!="unknown" else None)
        risks.append(record)
    cw=session.client("cloudwatch")
    for node,attrs in g.nodes.items():
        if node.startswith("node:") and "instance" in attrs:
            series(node,"AWS/EC2 CPUUtilization",300,lambda:cloudwatch(cw,"AWS/EC2","CPUUtilization",
                   {"InstanceId":attrs["instance"]},now-7200,now,300))
        if node.startswith("lambda:") and "timeoutMs" in attrs:
            series(node,"AWS/Lambda Duration percent of timeout",300,
                   lambda:[(t,100*v/attrs["timeoutMs"]) for t,v in cloudwatch(cw,"AWS/Lambda","Duration",
                           {"FunctionName":node.split(":")[1]},now-7200,now,300)])
        if node.startswith("rds:"):
            series(node,"AWS/RDS CPUUtilization",300,lambda:cloudwatch(cw,"AWS/RDS","CPUUtilization",
                   {"DBInstanceIdentifier":node.split(":")[1]},now-7200,now,300))
    # Local Prometheus targets are not the EKS deployment.
    local=g.node("local:"+APP)
    series(local,"prometheus: scrape unavailable percent",60,
           lambda:prometheus('100 * (1 - min(up{job="cloudsentinel-test-workload"}))',now-1800,now))
    for r in risks:
        if local_ai and not r["node"].startswith("local:"):
            r["advisory"]=advise(r)
    warnings=db.persist(now,g,risks)
    result=dict(evidenceType="live",timestamp=now,graph=vars(g),singlePoints=g.single_points(),risks=risks,
                warningEntries=[event_entry(w) for w in warnings])
    (folder/"inventory.json").write_text(json.dumps(result,indent=2))
    return result


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-ai",action="store_true")
    args=parser.parse_args()
    session=boto3.Session(profile_name="cloudsentinel-admin",region_name=REGION)
    print(json.dumps(collect(session,Path("reports/discovery"),int(time.time()),args.local_ai)["risks"]))
