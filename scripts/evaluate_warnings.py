"""Deterministic synthetic benchmark. No cloud calls or event submission."""
import argparse
import json
import random
import statistics
from pathlib import Path

from control_plane.telemetry.dependencies import Graph
from control_plane.telemetry.prediction import predict,risk
from control_plane.telemetry.prevention import advise
from control_plane.telemetry.warnings import Snapshots,event_entry
from tempfile import TemporaryDirectory

OUT=Path("reports/discovery")
T=1700000000


def cases(seed=407):
    rng=random.Random(seed)
    for kind in ("stable","spike","rise","plateau","jump","drift","missing"):
        for _ in range(40):
            level=rng.uniform(15,60)
            base=rng.uniform(62,89)
            slope=rng.uniform(1,5)
            jump=rng.randint(1,10)
            points=[]
            for i in range(-29,11):
                value=level
                if kind in ("rise","plateau","missing"):
                    value=max(15,base+slope*(min(i,0) if kind=="plateau" else i))
                if kind=="drift":
                    value=65+.8*i
                if kind=="spike" and i==0:
                    value=99
                if kind=="jump" and i>=jump:
                    value=98
                if kind=="missing" and i in (-2,-1):
                    continue
                points.append((T+60*i,min(100,max(0,value+rng.gauss(0,1.4)))))
            yield kind,points


def evaluate():
    counts=dict(tp=0,fp=0,tn=0,fn=0,abstained=0)
    leads=[]
    rows=[]
    for kind,points in cases():
        past=[p for p in points if p[0]<=T]
        first=next((t for t,v in points if t>T and v>=95),None)
        decision=predict(past,T)
        if decision["state"]=="unknown":
            outcome="abstained"
        elif decision["state"]=="warning":
            outcome="tp" if first else "fp"
        else:
            outcome="fn" if first else "tn"
        counts[outcome]+=1
        if outcome=="tp":
            leads.append(first-T)
        rows.append(dict(kind=kind,outcome=outcome,actualLeadSeconds=first-T if first else None,
                         forecastSeconds=decision.get("forecastSeconds")))
    tp,fp,tn,fn=(counts[k] for k in ("tp","fp","tn","fn"))
    return dict(seed=407,thresholdPercent=95,horizonSeconds=600,windows=len(rows),**counts,
        accuracy=(tp+tn)/(tp+tn+fp+fn),falsePositiveRate=fp/(fp+tn),recall=tp/(tp+fn),
        coverage=(tp+tn+fp+fn)/len(rows),missedDuringAbstention=sum(
            r["outcome"]=="abstained" and bool(r["actualLeadSeconds"]) for r in rows),
        medianLeadSeconds=statistics.median(leads),meanLeadSeconds=statistics.mean(leads),cases=rows)


def scenario():
    g=Graph()
    g.link("api","service","fixture:api/upstream")
    g.node("api",boundary=True)
    for i in (1,2):
        g.link("service",f"pod{i}","fixture:selector",group="replicas")
        g.link(f"pod{i}",f"worker{i}","fixture:nodeName")
        g.link(f"pod{i}","database","fixture:explicit database endpoint")
    g.node("database",singleton="Single-AZ")
    return g


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-ai",action="store_true")
    args=parser.parse_args()
    OUT.mkdir(exist_ok=True,parents=True)
    result=evaluate()
    (OUT/"benchmark.json").write_text(json.dumps(result,indent=2))
    print({k:v for k,v in result.items() if k!="cases"})
    g=scenario()
    r=risk(g,"database",predict([(T+60*i,80+i*3) for i in range(-15,1)],T),
           [{"status":"failed"},{"status":"timeout"}])
    r["metric"]="CPUUtilization"
    if args.local_ai:
        r["advisory"]=advise(r)
    temp=TemporaryDirectory()
    store=Snapshots(str(Path(temp.name)/"synthetic.sqlite"))
    warnings=store.persist(T,g,[r])
    repeated=store.persist(T+60,g,[r])
    if warnings:
        example=warnings[0]
        evidence=dict(risk=r,duplicateCount=len(repeated),singleWorker=g.impact("worker1"),
                      bothWorkers=g.impact("worker1","worker2"),singlePoints=g.single_points(),
                      warning=event_entry(example),simulation=event_entry(example,simulation=True))
        (OUT/"cascade.json").write_text(json.dumps(evidence,indent=2))
        print(r)
    temp.cleanup()
