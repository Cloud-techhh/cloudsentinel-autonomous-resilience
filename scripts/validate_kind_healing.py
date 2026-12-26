"""Kind-only simulated operator decisions and readiness fault. Use a disposable namespace."""
import json
import os
import subprocess
import time
from pathlib import Path

from control_plane.recovery.healing import Kind,Healer,Approval,CTX,NS,require

root=Path("reports/hardening")
root.mkdir(exist_ok=True,parents=True)


def main():
    kube=Kind(os.environ["KUBECONFIG"])
    start=kube.observe()
    require(len(start["pods"])==2 and all(p["ready"] for p in start["pods"].values()),"unsafe start")
    uid,pod=next(iter(start["pods"].items()))
    # Only the local fixture setup has exec rights. Recovery impersonates the restricted SA.
    subprocess.run(kube.base[:7]+["-n",NS,"exec",pod["name"],"--","touch","/tmp/hold-readiness"],check=True)
    for _ in range(30):
        time.sleep(.5)
        if not kube.observe()["pods"][uid]["ready"]:
            break
    else:
        raise RuntimeError("no readiness failure")
    db=root/("kind-"+str(time.time_ns())+".sqlite")
    approvals={}
    runner=Healer(kube,db,approvals.get,(root/"STOP").exists)
    results={}
    def exercise(key,action,target,expected):
        approvals[key]=Approval(key,action,target,"simulated-kind-reviewer",time.time()+120)
        outcome=runner.execute(key,action)
        history=runner.store.list_audit(key)
        results[key]=dict(outcome=outcome,audit=history,chainVerified=runner.audit.verify_chain(history))
        (root/"kind.json").write_text(json.dumps(results,indent=2))
        print(key,outcome,history[-2]["payload"].get("reason",""))
        require(outcome==expected and results[key]["chainVerified"],"unexpected outcome")
    exercise("replacement","restart-workload",uid,"passed")
    # Deliberately expire verification for a real, reversible scale-up.
    runner.timeout=0
    exercise("rollback","scale-up",start["uid"],"rolled-back")
    runner.timeout=60
    exercise("scale","scale-up",start["uid"],"passed")
    kube.scale(kube.observe(),2)
    for _ in range(30):
        time.sleep(.5)
        try:
            final=kube.observe()
        except RuntimeError:
            continue
        if len(final["pods"])==2 and all(p["ready"] for p in final["pods"].values()):
            (root/"kind-final.json").write_text(json.dumps(final,indent=2))
            return
    raise RuntimeError("fixture reset did not converge")


if __name__=="__main__":
    main()
