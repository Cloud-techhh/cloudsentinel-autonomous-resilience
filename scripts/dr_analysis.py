"""Offline advisory for an isolated restore. Never forward raw ledger data."""
import json
import sys
import time
from pathlib import Path
from control_plane.ai.advisor import validate
from control_plane.ai.providers import Ollama,Limits


def analyze(result,model):
    facts=dict(rto=round(result["rtoSeconds"],3),rpo=round(result["rpoSeconds"],3),
               targetRTO=300,targetRPO=60,sourceRows=result["original"]["rows"],
               walRows=result["pitr"]["rows"],ledgerReplayed=result["replayed"],
               checksumsEqual=result["original"]["actualSHA256"]==result["reconciled"]["actualSHA256"])
    prompt="""Analyze a local PostgreSQL crash drill. Physical backup and WAL restored to a selected
named point. External ledger reconciliation then restored the remaining committed transactions.
RPO measures age of the selected point in seconds before ledger replay. Do not infer AWS performance.
Return only JSON. Fields: summary (one sentence including numeric RTO and RPO),
impact (one sentence with number replayed and data consistency), causes (one object in a list
with cause describing the injected crash, confidence from 0 to 1, refs ["current"]),
gaps (one uncertainty string in a list), recommendation null, prevention empty list.
Use all six keys and no others. Example structure:
{"summary":"short measured findings","impact":"observed integrity","causes":[{"cause":"injected database crash","confidence":1,"refs":["current"]}],"gaps":["limitation"],"recommendation":null,"prevention":[]}
The crash occurred AFTER the named point.
Use only letters, numbers, spaces, periods and commas in prose. No commands or instructions.
""" + json.dumps(facts,allow_nan=False)
    start=time.monotonic()
    answer=model.generate(prompt)
    if not answer.complete:
        raise ValueError("incomplete advisory")
    report=validate(answer.text,{"current":{"signal":"data-loss"}})
    return dict(report,measurement=facts,model=model.model,inputTokens=answer.inputs,
                outputTokens=answer.outputs,latencyMs=round((time.monotonic()-start)*1000))


if __name__=="__main__":
    folder=Path(sys.argv[1])
    result=json.loads((folder/"result.json").read_text())
    model=Ollama("qwen3:4b-instruct-2507-q4_K_M",Limits(90,0,500))
    try:
        report=analyze(result,model)
    except Exception as error:
        report=dict(status="fallback",executionAuthorized=False,reason=type(error).__name__)
    (folder/"advisory.json").write_text(json.dumps(report,indent=2))
    print(report)
