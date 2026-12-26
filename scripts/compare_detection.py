"""Run with python -m scripts.compare_detection. Never modifies the original fixtures."""
import json
import random
import statistics
from pathlib import Path
from scripts.evaluate_warnings import evaluate, T
from control_plane.telemetry.prediction import predict

OUT=Path("reports/hardening")


def held_out():
    # Independent scenario generator. Cutoff precedes all labels.
    rng=random.Random(70199)
    for family in ("ramp","burst","step","steady","level-off","accelerating","gap"):
        for _ in range(50):
            offset=rng.uniform(48,87)
            rate=rng.uniform(1.2,4.8)
            change=rng.randint(1,9)
            stop=rng.randint(-7,-2)
            series=[]
            for i in range(-29,11):
                v=offset
                if family in ("ramp","gap"):
                    v+=rate*i
                elif family=="step" and i>=change:
                    v=99
                elif family=="burst" and -1<=i<=0:
                    v=88
                elif family=="level-off":
                    v+=rate*min(0,i-stop)
                elif family=="accelerating":
                    v+=rate*i+.12*i*i if i>-10 else -rate*10+12
                if family=="gap" and -4<=i<=0:
                    continue
                series.append((T+60*i,max(0,min(100,v+rng.gauss(0,2)))))
            yield family,series


def score():
    rows=[]
    for kind,series in held_out():
        d=predict([p for p in series if p[0]<=T],T)
        lead=next((t-T for t,x in series if t>T and x>=95),None)
        label="abstained" if d["state"]=="unknown" else (
            ("tp" if lead else "fp") if d["state"]=="warning" else ("fn" if lead else "tn"))
        rows.append(dict(kind=kind,outcome=label,actualLeadSeconds=lead))
    tp,tn,fp,fn,ab=[sum(r["outcome"]==v for r in rows) for v in ["tp","tn","fp","fn","abstained"]]
    leads=[r["actualLeadSeconds"] for r in rows if r["outcome"]=="tp"]
    return dict(seed=70199,windows=len(rows),tp=tp,tn=tn,fp=fp,fn=fn,abstained=ab,
        missedDuringAbstention=sum(bool(r["actualLeadSeconds"]) and r["outcome"]=="abstained" for r in rows),
        accuracy=(tp+tn)/(tp+tn+fp+fn),recall=tp/(tp+fn),falsePositiveRate=fp/(fp+tn),
        medianLeadSeconds=statistics.median(leads) if leads else None,cases=rows)


if __name__=="__main__":
    original=json.loads(Path("reports/discovery/benchmark.json").read_text())
    new=evaluate()
    assert [(x["kind"],x["actualLeadSeconds"]) for x in new["cases"]]==[(x["kind"],x["actualLeadSeconds"]) for x in original["cases"]]
    for name,r in [("original",original),("hardened",new),("held-out",score())]:
        (OUT/(name+".json")).write_text(json.dumps(r,indent=2))
        print(name,{k:v for k,v in r.items() if k!="cases"})
