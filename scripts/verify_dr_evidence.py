"""Check independently persisted drill evidence without Docker or cloud access."""
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from control_plane.recovery.postgres import checksum, require


def verify(folder):
    result=json.loads((folder/"result.json").read_text())
    entries=[json.loads(line) for line in (folder/"ledger.jsonl").read_text().splitlines()]
    rows=[e["row"] for e in entries]
    require(result["status"]=="passed" and result["auditVerified"],"incomplete recovery")
    require([r[0] for r in rows]==list(range(1,len(rows)+1)),"non-contiguous IDs")
    for phase in ["original","pitr","reconciled","promoted","preFailback","reseeded","failback"]:
        facts=result[phase]
        count=facts["rows"]
        require(0<count<=len(rows) and facts["entries"]==2*count and facts["broken"]==0,phase)
        require(checksum(rows[:count])==facts["actualSHA256"]==facts["expectedSHA256"],phase)
    require(len(rows)==result["failback"]["rows"],"missing final transfers")
    require(result["original"]==result["reconciled"] and result["preFailback"]==result["reseeded"],"data mismatch")
    require(result["replayed"]+result["pitr"]["rows"]==result["original"]["rows"],"replay gap")
    failed=datetime.fromisoformat(result["failureAt"])
    restored=datetime.fromisoformat(result["readyAt"])
    archived=entries[result["point"]["count"]-1]["commitEpoch"]
    require((restored-failed).total_seconds()==result["rtoSeconds"],"RTO mismatch")
    require(round(failed.timestamp()-archived,6)==result["rpoSeconds"],"RPO mismatch")
    with closing(sqlite3.connect(f"file:{folder}/audit.sqlite?mode=ro",uri=True)) as db:
        require(db.execute("SELECT count(*) FROM snapshots").fetchone()[0]==1,"monitoring")
        require(db.execute("SELECT count(*) FROM audit_events").fetchone()[0]==len(json.loads(
            (folder/"audit.json").read_text())),"audit records")
    return dict(rows=len(rows),verifiedPhases=7,rto=result["rtoSeconds"],rpo=result["rpoSeconds"])


if __name__=="__main__":
    print(json.dumps(verify(Path(sys.argv[1])),indent=2))
