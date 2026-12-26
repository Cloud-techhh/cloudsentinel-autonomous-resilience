"""Local-only PostgreSQL physical recovery. No network, AWS client or persistent credentials."""
from .transactions import DDL, ROWS, CHECK, checksum
import json
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime,timezone
from pathlib import Path

from control_plane.audit.hash_chain import AuditHashChain
from control_plane.policy import evaluate_runbook
from control_plane.scoring.measure_recovery import measure_recovery
from control_plane.scoring import resilience_score
from control_plane.telemetry.warnings import Snapshots
from control_plane.telemetry.dependencies import Graph
from .healing import Approval, require

IMAGE="postgres:16-alpine"
BOOK="restore-data-snapshot"
ROOT=Path("reports/dr")
TARGET=300
RPO=60
BACKUP="pg_basebackup -U postgres -c fast -X stream --manifest-checksums=SHA256 -D "
VERIFY="pg_verifybackup -e "


def utc():
    return datetime.now(timezone.utc)


def select_point(points,at,archived):
    eligible=[p for p in points if p["verified"] and p["wal"] in archived and p["at"]<=at]
    require(eligible,"no verified recovery point")
    return max(eligible,key=lambda p:p["at"])


def readiness(age,lag,verified,consistent):
    fresh=max(0,round(100*(1-age/86400),2))
    return dict(backupAgeSeconds=round(age,3),freshness=fresh,
                readiness=round(fresh*.25+25*sum([lag<=RPO,verified,consistent]),2)
                if verified and consistent else 0)


def insert(row):
    i,ts,amount=map(int,row)
    return (f"BEGIN; INSERT INTO transfers VALUES({i},{ts},{amount}); "
            f"INSERT INTO entries VALUES({i},-1,{-amount}),({i},1,{amount}); COMMIT;")


class Drill:
    def __init__(self,approvals):
        self.name="csdr-"+uuid.uuid4().hex[:12]
        self.dir=ROOT/self.name
        self.dir.mkdir(parents=True)
        self.store=Snapshots(str(self.dir/"audit.sqlite"))
        self.store.create_incident(self.name,dict(status="started"))
        self.chain=AuditHashChain()
        self.approvals=approvals
        self.containers=[]
        self.volumes=[]
        self.rows=[]
        self.commits=[]
        self.points=[]
        self.lock=threading.Lock()
        self.done=threading.Event()
        self.errors=[]
        self.results={}

    def monitor(self):
        graph=Graph()
        graph.link("local:restore","local:base","pg_verifybackup")
        graph.link("local:restore","local:wal","pg_create_restore_point")
        graph.link("local:reconciliation","local:restore","ordered checksum")
        graph.link("local:reconciliation","local:ledger","fsync ledger.jsonl")
        metrics=self.results.get("readiness",dict(readiness=0))
        ok=self.results.get("status")=="passed" and metrics["readiness"]>=90
        observation=dict(state="normal" if ok else "warning",**metrics)
        self.store.persist(int(time.time()),graph,[dict(node="local:restore",metric="dr-readiness",
                           score=100-metrics["readiness"],observation=observation)])


    def audit(self,event,**data):
        prior=self.store.list_audit(self.name)
        body=dict(recordedUTC=utc().isoformat(),**data)
        signature=self.chain.sign(self.name,event,"local-dr",body,prior[-1]["signature"] if prior else None)
        self.store.append_audit(self.name,event,"local-dr",body,signature)

    def guard(self,stage=None):
        require(not (ROOT/"STOP").exists(),"emergency stop")
        if stage:
            a=self.approvals.get(stage)
            allowed=(a is not None and a.incident==self.name and a.target==stage and a.action==BOOK
                     and a.reviewer and a.expires>time.time())
            decision=evaluate_runbook(BOOK,human_approved=bool(allowed))
            self.audit("policy",stage=stage,allowed=decision.allowed,reviewer=a.reviewer if a else None)
            require(decision.allowed,"approval required")

    def docker(self,*args,timeout=45):
        return subprocess.run(["docker",*args],check=True,text=True,capture_output=True,
                              timeout=timeout).stdout.strip()

    def volume(self,label):
        name=self.name+"-"+label
        self.docker("volume","create","--label","cloudsentinel.dr="+self.name,name)
        self.volumes.append(name)
        return name

    def launch(self,label,command,mounts=()):
        self.guard()
        name=self.name+"-"+label
        args=["run","--pull=never","--network","none","-d","--name",name,
              "--label","cloudsentinel.dr="+self.name,"-e","POSTGRES_HOST_AUTH_METHOD=trust",
              "-e","POSTGRES_INITDB_ARGS=--data-checksums","--memory=512m"]
        for mount in mounts:
            args+=["-v",mount]
        cid=self.docker(*args,IMAGE,"sh","-ec",command)
        self.containers.append(cid)
        return cid

    def sql(self,c,sql,timeout=10):
        return self.docker("exec","-u","postgres",c,"psql","-X","-qAt","-v","ON_ERROR_STOP=1",
                           "-d","postgres","-c",sql,timeout=timeout)

    def shell(self,c,cmd,timeout=45):
        return self.docker("exec","-u","postgres",c,"sh","-ec",cmd,timeout=timeout)

    def ready(self,c,timeout=30):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            self.guard()
            if self.docker("inspect","-f","{{.State.Running}}",c)=="false":
                raise RuntimeError("database exited")
            try:
                if self.sql(c,"SELECT NOT pg_is_in_recovery() AND current_setting('transaction_read_only')='off'")=="t":
                    return
            except subprocess.CalledProcessError:
                pass
            time.sleep(.15)
        raise TimeoutError("restore timeout")

    def append(self,c):
        self.guard()
        row=[len(self.rows)+1,time.time_ns()//1000,100+len(self.rows)*7]
        self.sql(c,insert(row))
        committed=float(self.sql(c,f"SELECT extract(epoch from pg_xact_commit_timestamp(xmin)) FROM transfers WHERE id={row[0]}"))
        with (self.dir/"ledger.jsonl").open("a") as log:
            log.write(json.dumps(dict(row=row,commitEpoch=committed))+"\n")
            log.flush()
            os.fsync(log.fileno())
        self.rows.append(row)
        self.commits.append(committed)

    def writer(self,c):
        try:
            while not self.done.wait(.1):
                with self.lock:
                    if not self.done.is_set():
                        self.append(c)
        except Exception as exc:
            self.errors.append(exc)
            self.done.set()

    def verify(self,c,expected):
        rows=[list(map(int,line.split("|"))) for line in self.sql(c,ROWS).splitlines()]
        broken=int(self.sql(c,CHECK))
        legs=int(self.sql(c,"SELECT count(*) FROM entries"))
        facts=dict(rows=len(rows),entries=legs,expectedRows=len(expected),broken=broken,
                   actualSHA256=checksum(rows),expectedSHA256=checksum(expected))
        self.audit("integrity",**facts)
        require(rows==expected and legs==2*len(rows) and broken==0,"transaction mismatch")
        return facts

    def archive(self,c):
        with self.lock:
            self.append(c)
            name="checkpoint_"+str(len(self.points))
            wal=self.sql(c,f"SELECT pg_walfile_name(pg_create_restore_point('{name}'))")
            point=dict(name=name,wal=wal,at=time.time(),count=len(self.rows),verified=False)
            self.sql(c,"SELECT pg_switch_wal()")
        self.shell(c,f'for i in $(seq 1 40); do test -s /vault/wal/{wal} && exit 0; sleep 0.25; done; exit 1')
        point["verified"]=True
        self.points.append(point)
        self.audit("archived",**point)

    def restore(self,label,point,mode="normal"):
        path="/vault/wal"
        if mode=="missing":
            path="/missing"
        delay="sleep 5;" if mode=="timeout" else ""
        command=f'''{delay} su-exec postgres pg_verifybackup -e /vault/base
cp -a /vault/base/. "$PGDATA/"
chmod 700 "$PGDATA"
touch "$PGDATA/recovery.signal"
exec docker-entrypoint.sh postgres -c listen_addresses='' -c track_commit_timestamp=on \
-c "restore_command=cp {path}/%f %p" -c recovery_target_name={point['name']} \
-c recovery_target_action=promote'''
        mounts=[self.vault+":/vault:ro"]
        if label=="standby":
            mounts.append(self.seed+":/reseed")
            command='chown postgres:postgres /reseed; '+command
        c=self.launch(label,command,mounts)
        self.ready(c,.5 if mode=="timeout" else 45)
        return c

    def cleanup(self):
        self.done.set()
        for cid in reversed(self.containers):
            self.docker("rm","-fv",cid)
        for name in self.volumes:
            self.docker("volume","rm",name)

    def run(self):
        self.guard("failure")
        self.vault=self.volume("archive")
        self.seed=self.volume("seed")
        primary=self.launch("primary",'''mkdir /vault/wal; chown -R postgres:postgres /vault
exec docker-entrypoint.sh postgres -c listen_addresses='' -c track_commit_timestamp=on \
-c archive_mode=on -c archive_timeout=15s \
-c 'archive_command=test ! -f /vault/wal/%f && cp %p /vault/wal/%f.tmp && mv /vault/wal/%f.tmp /vault/wal/%f'
''',[self.vault+":/vault"])
        self.ready(primary)
        self.sql(primary,DDL)
        for _ in range(5):
            self.append(primary)
        thread=threading.Thread(target=self.writer,args=(primary,))
        thread.start()
        try:
            self.shell(primary,BACKUP+"/vault/base")
            backed=time.time()
            self.shell(primary,VERIFY+"/vault/base")
            self.audit("base-backup",verified=True,algorithm="SHA256")
            self.archive(primary)
            self.archive(primary)
            time.sleep(1.2)
        finally:
            self.done.set()
            thread.join()
        require(not self.errors,"transaction producer failed")
        original=self.verify(primary,self.rows)
        archived=set(self.shell(primary,"ls /vault/wal").split())
        self.guard("failure")
        failed=utc()
        self.docker("kill","--signal=KILL",primary)
        require(self.docker("inspect","-f","{{.State.Running}}",primary)=="false","primary not fenced")
        self.audit("fenced",failureAt=failed.isoformat())
        self.guard("restore")
        point=select_point(self.points,failed.timestamp(),archived)
        count=point["count"]
        self.audit("selected",**point)
        standby=self.restore("standby",point)
        pitr=self.verify(standby,self.rows[:count])
        lost=len(self.rows)-count
        last=self.commits[count-1]
        lag=round(max(0,failed.timestamp()-last),6)
        gap=round(self.commits[-1]-last,6)
        self.guard("failover")
        require(lag<=RPO and (utc()-failed).total_seconds()<TARGET,"unsafe recovery window")
        # Replay only the verified external suffix before exposing a writable endpoint.
        ledger=[json.loads(line)["row"] for line in (self.dir/"ledger.jsonl").read_text().splitlines()]
        require(ledger==self.rows,"external ledger mismatch")
        for row in ledger[count:]:
            self.guard()
            self.sql(standby,insert(row))
        reconciled=self.verify(standby,ledger)
        self.guard("failover")
        self.append(standby)
        promoted=self.verify(standby,self.rows)
        ready=utc()
        measured=measure_recovery(failed,ready,0,lag,TARGET)
        self.audit("failover",readyAt=ready.isoformat(),rto=measured.rto_seconds,lag=lag)
        self.results.update(lastArchivedCommitEpoch=last,latestAcknowledgedCommitEpoch=self.commits[len(ledger)-1],
            unreconciledRows=len(ledger)-reconciled["rows"],failureAt=failed.isoformat(),readyAt=ready.isoformat(),
            rtoSeconds=measured.rto_seconds,rpoSeconds=lag,commitGapSeconds=gap,
            point=point,replayed=lost,original=original,pitr=pitr,reconciled=reconciled,
            promoted=promoted,readiness=readiness(failed.timestamp()-backed,lag,True,True),
            resilienceScore=resilience_score(measured.passed,lag<=RPO,0,1))
        # Continue accepting transfers on the promoted writer before a quiesced reseed.
        self.done.clear()
        thread=threading.Thread(target=self.writer,args=(standby,))
        thread.start()
        try:
            time.sleep(1)
        finally:
            self.done.set()
            thread.join()
        require(not self.errors and len(self.rows)>promoted["rows"],"no standby transactions")
        self.results["preFailback"]=self.verify(standby,self.rows)
        self.guard("failback")
        self.shell(standby,BACKUP+"/reseed/base")
        self.shell(standby,VERIFY+"/reseed/base")
        self.docker("stop","-t","10",standby)
        require(self.docker("inspect","-f","{{.State.Running}}",standby)=="false","standby not fenced")
        self.guard("failback")
        returned=self.launch("primary-reseeded",'''cp -a /reseed/base/. "$PGDATA/"; chmod 700 "$PGDATA"
exec docker-entrypoint.sh postgres -c listen_addresses='' -c track_commit_timestamp=on''',[self.seed+":/reseed:ro"])
        self.ready(returned)
        self.results["reseeded"]=self.verify(returned,self.rows)
        self.append(returned)
        self.results["failback"]=self.verify(returned,self.rows)
        self.audit("failback",verified=True)
        self.negative_tests(point,ledger[:count])

    def negative_tests(self,point,expected):
        tests={}
        corrupt=self.launch("corrupt",'''cp -a /vault/base /tmp/damaged
printf X >> /tmp/damaged/global/pg_control
exec su-exec postgres pg_verifybackup -e /tmp/damaged''',[self.vault+":/vault:ro"])
        require(self.docker("wait",corrupt)!="0","corrupt backup passed")
        def logs(c):
            r=subprocess.run(["docker","logs",c],text=True,capture_output=True,timeout=10)
            return r.stdout+r.stderr
        evidence=logs(corrupt)
        require("pg_control" in evidence and "error" in evidence,"unexpected verifier error: "+evidence[-250:])
        tests["corrupt"]=evidence.strip()[-200:]
        try:
            self.restore("missing",point,"missing")
        except RuntimeError as e:
            evidence=logs(self.containers[-1])
            require("recovery ended before configured recovery target was reached" in evidence,
                    "unexpected WAL failure: "+evidence[-350:])
            tests["missingWAL"]="target not reached"
        try:
            self.restore("timeout",point,"timeout")
        except TimeoutError:
            self.docker("kill",self.containers[-1])
            tests["timeout"]="candidate fenced"
        invalid=self.restore("invalid",point)
        self.sql(invalid,"UPDATE transfers SET amount=amount+1 WHERE id=1")
        try:
            self.verify(invalid,expected)
        except RuntimeError as e:
            require(str(e)=="transaction mismatch","unexpected failure")
            tests["inconsistent"]="candidate rejected"
        require(len(tests)==4,"failed to reject recovery")
        self.results["negativeTests"]=tests
        self.audit("negative-tests",**tests)

    def execute(self):
        try:
            self.run()
            self.results["status"]="passed" if self.results["rtoSeconds"]<=TARGET else "failed"
        except Exception as exc:
            self.results["status"]="failed"
            self.results["readiness"]={"readiness":0}
            self.audit("aborted",reason=str(exc))
            raise
        finally:
            try:
                self.cleanup()
            finally:
                self.monitor()
                audit=self.store.list_audit(self.name)
                self.results["auditVerified"]=self.chain.verify_chain(audit)
                self.store.update_incident(self.name,self.results,self.results["status"])
                (self.dir/"audit.json").write_text(json.dumps(audit,indent=2))
                (self.dir/"result.json").write_text(json.dumps(self.results,indent=2))
                print(self.dir,flush=True)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--simulate-approvals",action="store_true")
    args=parser.parse_args()
    drill=Drill({})
    if args.simulate_approvals:
        for stage in ("failure","restore","failover","failback"):
            drill.approvals[stage]=Approval(drill.name,BOOK,stage,"simulated-dr-reviewer",time.time()+600)
    try:
        drill.execute()
    except subprocess.CalledProcessError as e:
        print(e.stderr[-500:])
        raise
