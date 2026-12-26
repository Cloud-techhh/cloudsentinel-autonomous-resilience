"""Offline ZIP smoke test and dashboard examples. No network calls."""
import json
import os
from pathlib import Path
from unittest.mock import patch
import boto3
from moto import mock_aws
import jsonschema
from control_plane.telemetry import monitor
from control_plane.telemetry.incidents import Journal, normalize

assert ".zip/" in monitor.__file__
out=Path("reports/telemetry")
schema=json.loads(Path("contracts/telemetry-v1.schema.json").read_text())
with mock_aws():
    db=boto3.resource("dynamodb")
    t=db.create_table(TableName="incidents",BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName":k,"KeyType":v} for k,v in [("pk","HASH"),("sk","RANGE")]],
        AttributeDefinitions=[dict(AttributeName=k,AttributeType="S") for k in ["pk","sk"]])
    live=json.loads((out/"live.json").read_text())
    now=live["retrievedAt"]
    view=Journal(t,"live")
    for r in live["readings"]+[live["localProbe"]]:
        view.record(r)
    data=view.page("state",now)
    jsonschema.validate(data,schema)
    (out/"local-render-live-state.json").write_text(json.dumps(data,indent=2))
    for kind in ("synthetic","simulated"):
        j=Journal(t,kind)
        for delta,level,value in [(-900,"warning",91),(-600,"critical",97),(-300,"unknown",None),(0,"healthy",50)]:
            stamp=now+delta
            j.record(normalize("fixture","CPUUtilization","cloudwatch",stamp,value,level,
                               kind=kind,sampled=stamp if value is not None else None))
        page=j.page("event",now)
        assert len(page["rows"])==3
        jsonschema.validate(page,schema)
        (out/(kind+"-events.json")).write_text(json.dumps(page,indent=2))
    print("ZIP imports, live snapshot rendering in local Moto, synthetic and simulated histories, dashboard schema passed.")
