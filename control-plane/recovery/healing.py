"""Bounded recovery runner for isolated Kind tests only. No forecast dispatch."""
import json
import re
import sqlite3
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from control_plane.audit.hash_chain import AuditHashChain
from control_plane.policy import evaluate_runbook, approval_required
from control_plane.orchestrator.recovery_verifier import verify_recovery
from control_plane.scheduler.leases import ExperimentLeaseManager
from control_plane.store.sqlite_store import IncidentStore
from control_plane.telemetry.dependencies import Graph
from control_plane.telemetry.discovery import APP

from .assessment import NS, pod_status
CTX="kind-cloudsentinel-local"
LOCK=NS+"/"+APP


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


class Kind:
    def __init__(self, kubeconfig):
        self.base=["kubectl","--kubeconfig",str(Path(kubeconfig).resolve()),"--context",CTX]
        server=subprocess.check_output(self.base+["config","view","--minify","-o",
            "jsonpath={.clusters[0].cluster.server}"],text=True,timeout=5)
        require(re.fullmatch(r"https://127\.0\.0\.1:\d+",server),"Kind loopback required")
        self.base+=["--server",server,"--as=system:serviceaccount:"+NS+":recovery","-n",NS]

    def call(self,*args,data=None):
        return json.loads(subprocess.check_output(self.base+list(args),input=data,text=True,timeout=6))

    def observe(self):
        def get(*args):
            return self.call("get",*args,"-o","json")
        deployment=get("deployment",APP)
        uid=deployment["metadata"]["uid"]
        desired=deployment["spec"]["replicas"]
        status=deployment["status"]
        require(status["observedGeneration"]==deployment["metadata"]["generation"] and
                status.get("updatedReplicas")==desired,"rollout in progress")
        label="app.kubernetes.io/name="+APP
        rs={r["metadata"]["uid"] for r in get("rs","-l",label)["items"]
            if any(o.get("controller") and o["uid"]==uid for o in r["metadata"].get("ownerReferences",[]))}
        pods={}
        for pod in get("pods","-l",label)["items"]:
            meta=pod["metadata"]
            require(any(o.get("controller") and o["uid"] in rs for o in meta.get("ownerReferences",[])),
                    "foreign pod")
            if meta.get("deletionTimestamp"):
                continue
            state=pod_status(pod["status"])
            pods[meta["uid"]]=dict(name=meta["name"],ready=state=="ready",state=state,version=meta["resourceVersion"])
        pdb=get("pdb",APP)
        require(pdb["spec"].get("minAvailable")==1 and pdb["status"].get("expectedPods")==desired
                and pdb["status"]["currentHealthy"]>=1,"disruption budget")
        health=self.call("get","--raw",f"/api/v1/namespaces/{NS}/services/{APP}:80/proxy/ready")
        require(health["status"]=="ready","endpoint unhealthy")
        container,=deployment["spec"]["template"]["spec"]["containers"]
        require(container["name"]=="test-workload","unexpected container")
        return dict(uid=uid,image=container["image"],desired=desired,pods=pods,generation=deployment["metadata"]["generation"],
                    version=deployment["metadata"]["resourceVersion"],endpoint=True,pdbMinimum=1)

    def evict(self,uid,pod):
        name=pod["name"]
        payload=dict(apiVersion="policy/v1",kind="Eviction",metadata=dict(name=name,namespace=NS),
                     deleteOptions=dict(preconditions=dict(uid=uid,resourceVersion=pod["version"])))
        self.call("create","--raw",f"/api/v1/namespaces/{NS}/pods/{name}/eviction","-f","-",
                  data=json.dumps(payload))

    def scale(self,before,count):
        require((before["desired"],count) in ((2,3),(3,2),(1,2)),"scale bounds")
        patch=[dict(op="test",path="/metadata/resourceVersion",value=before["version"]),
               dict(op="replace",path="/spec/replicas",value=count)]
        self.call("patch","deployment",APP,"--subresource=scale","--type=json","-p",json.dumps(patch),"-o","json")


    def rollback_image(self,before,image):
        path="/spec/template/spec/containers/0/image"
        patch=[dict(op="test",path="/metadata/resourceVersion",value=before["version"]),
               dict(op="test",path="/metadata/uid",value=before["uid"]),
               dict(op="test",path=path,value=before["image"]),
               dict(op="replace",path=path,value=image)]
        self.call("patch","deployment",APP,"--type=json","-p",json.dumps(patch),"-o","json")


@dataclass(frozen=True)
class Approval:
    incident: str
    action: str
    target: str
    reviewer: str
    expires: float
    generation: int | None = None
    image: str | None = None


class Healer:
    def __init__(self,client,path,approvals,stop,timeout=60,secret=None,*,known_good=None):
        self.known_good=known_good
        self.client=client
        self.store=IncidentStore(str(path))
        self.leases=ExperimentLeaseManager(str(path))
        self.audit=AuditHashChain(secret)
        self.approvals=approvals
        self.stop=stop
        self.timeout=min(timeout,60)
        with self.store._get_connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS breaker (scope TEXT PRIMARY KEY, failures INTEGER, until REAL)")

    def circuit(self,success=None):
        with self.store._get_connection() as db:
            row=db.execute("SELECT failures,until FROM breaker WHERE scope=?",(LOCK,)).fetchone()
            if success is None:
                return bool(row and row["until"]>time.time())
            count=0 if success else (row[0] if row else 0)+1
            db.execute("INSERT OR REPLACE INTO breaker VALUES (?,?,?)",
                       (LOCK,count,time.time()+300 if count>=2 else 0))

    def execute(self,incident,action,source="observed",*,binding=None):
        store=self.store
        owner=uuid.uuid4().hex
        if store.get_incident(incident):
            return "duplicate"
        try:
            store.create_incident(incident,dict(action=action,status="checking"))
        except sqlite3.IntegrityError:
            if store.get_incident(incident):
                return "duplicate"
            raise
        def log(stage,**fields):
            rows=store.list_audit(incident)
            prev=rows[-1]["signature"] if rows else None
            payload=dict(time=time.time(),**fields)
            sig=self.audit.sign(incident,stage,owner,payload,prev)
            store.append_audit(incident,stage,owner,payload,sig)
        def finish(status):
            log(status)
            store.update_incident(incident,dict(action=action),status)
            return status
        def check_stop():
            require(not self.stop(),"emergency stop")
        log("request",scope=LOCK,action=action,source=source)
        if not self.leases.acquire(LOCK,owner,300):
            return finish("busy")
        changed=False
        attempted=False
        try:
            require(source=="observed" and action in ("restart-workload","scale-up","recover-replicas","rollback-image"),"policy")
            require(not self.circuit(),"circuit open")
            check_stop()
            a=self.approvals(incident)
            require(a and a.incident==incident and a.action==action and a.reviewer and
                    time.time()<a.expires<=time.time()+600,"missing or expired approval")
            if action=="restart-workload":
                require(evaluate_runbook(action,human_approved=True).allowed,"policy denied")
            else:
                require(approval_required("high") and a.target,"high-risk approval required")
            log("approved",approval=vars(a))
            pre=self.client.observe()
            log("preflight",snapshot=pre)
            if binding is not None:
                require(binding["uid"]==pre["uid"] and int(binding["generation"])==pre["generation"]
                        and pre["endpoint"] is True and pre["pdbMinimum"]==1,"assessment drift")
                log("bound",spec={**binding,"generation":int(binding["generation"])})
            minimum=1 if action=="recover-replicas" else 2
            require(pre["desired"]==len(pre["pods"])==minimum,"replica drift")
            if action in ("recover-replicas","rollback-image"):
                require(a.target==pre["uid"] and a.generation==pre["generation"] and
                        pre["endpoint"] and pre["pdbMinimum"]==1,"unbound approval")
            bad=[uid for uid,p in pre["pods"].items() if not p["ready"]]
            graph=Graph()
            for uid in pre["pods"]:
                graph.link(APP,uid,"owned replica",group="replicas")
            target=3 if action=="scale-up" else 2
            if action=="rollback-image":
                require(len(bad)==1 and not graph.impact(bad[0]),"unsafe rollout")
                require(self.known_good and a.image==self.known_good and
                        re.fullmatch(r"[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}",a.image)
                        and pre["image"]!=a.image and pre["image"].split("@")[0]==a.image.split("@")[0],
                        "untrusted revision")
            elif action=="restart-workload":
                require(bad==[a.target] and not graph.impact(a.target),"blast radius or pod mismatch")
            else:
                require(not bad and pre["uid"]==a.target,"unhealthy or wrong deployment")
            log("blast-radius",replicasAtRisk=int(bool(bad)),survivors=minimum-len(bad),desired=target)
            check_stop()
            require(a==self.approvals(incident) and a.expires>time.time(),"approval revoked")
            check_stop()
            attempted=True
            if action=="rollback-image":
                self.client.rollback_image(pre,self.known_good)
            elif action=="restart-workload":
                self.client.evict(a.target,pre["pods"][a.target])
            else:
                self.client.scale(pre,target)
                changed=action=="scale-up"
            log("submitted")
            deadline=time.monotonic()+self.timeout
            while time.monotonic()<deadline:
                check_stop()
                try:
                    post=self.client.observe()
                except (RuntimeError,subprocess.SubprocessError,KeyError) as error:
                    log("waiting",reason=str(error))
                    time.sleep(.5)
                    continue
                ready={k for k,p in post["pods"].items() if p["ready"]}
                require(post["uid"]==pre["uid"],"deployment replaced")
                ok=len(ready)==len(post["pods"])==post["desired"]==target
                expected_generation=pre["generation"]+int(action!="restart-workload")
                require(post["generation"] in (pre["generation"],expected_generation),"concurrent rollout")
                ok=ok and post["generation"]==expected_generation and post.get("endpoint") is True and post.get("pdbMinimum")==1
                if action=="rollback-image":
                    ok=ok and post["image"]==self.known_good and ready.isdisjoint(pre["pods"])
                if action=="restart-workload":
                    ok=ok and a.target not in ready and len(ready-pre["pods"].keys())==1 and verify_recovery({
                        "runbookId":"kubernetes-pod-replacement-v1",
                        "incident":{"replacementReady":True,"readyReplicaCount":len(ready)}})["verified"]
                if ok:
                    check_stop()
                    log("verified",snapshot=post)
                    self.circuit(True)
                    return finish("passed")
                time.sleep(.5)
            raise TimeoutError("verification timeout")
        except Exception as exc:
            log("blocked-or-failed",reason=str(exc))
            if not attempted:
                return finish("blocked")
            self.circuit(False)
            if changed and not self.stop() and self.approvals(incident)==a and a.expires>time.time():
                try:
                    observed=self.client.observe()
                    require(observed["uid"]==pre["uid"] and observed["generation"]==pre["generation"]+1,
                            "concurrent change")
                    check_stop()
                    require(observed["desired"]==3 and a.expires>time.time() and self.approvals(incident)==a,
                            "rollback no longer authorized")
                    self.client.scale(observed,2)
                    log("rollback-submitted")
                    for _ in range(20):
                        time.sleep(.5)
                        try:
                            final=self.client.observe()
                        except (RuntimeError,subprocess.SubprocessError,KeyError):
                            continue
                        if (final["uid"]==pre["uid"] and final["generation"]==pre["generation"]+2
                                and final.get("endpoint") and final.get("pdbMinimum")==1
                                and final["desired"]==len(final["pods"])==2 and all(p["ready"] for p in final["pods"].values())):
                            log("rollback-verified",snapshot=final)
                            return finish("rolled-back")
                    raise TimeoutError("rollback verification")
                except Exception as rollback:
                    log("rollback-failed",reason=str(rollback))
            log("manual-review",reason="stop, ambiguous mutation or irreversible eviction")
            return finish("failed")
        finally:
            self.leases.release(LOCK,owner)
