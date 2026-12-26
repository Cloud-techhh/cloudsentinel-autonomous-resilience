"""Causal analysis of regularly sampled percentage series. Scores are not probabilities."""
from datetime import datetime,timezone
import json
import math
import statistics
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler


def cloudwatch(client, namespace, metric, dimensions, start, end, step=300):
    result=client.get_metric_statistics(Namespace=namespace,MetricName=metric,
        Dimensions=[{"Name":k,"Value":v} for k,v in dimensions.items()],
        StartTime=datetime.fromtimestamp(start,timezone.utc),EndTime=datetime.fromtimestamp(end,timezone.utc),
        Period=step,Statistics=["Average"])
    return sorted((int(x["Timestamp"].timestamp()),float(x["Average"])) for x in result["Datapoints"])


def prometheus(query,start,end,step=60):
    params=urlencode(dict(query=query,start=start,end=end,step=step))
    with build_opener(ProxyHandler({})).open("http://127.0.0.1:9090/api/v1/query_range?"+params,timeout=5) as r:
        data=json.load(r)
    if data["status"]!="success" or len(data["data"]["result"])!=1:
        raise ValueError("expected one Prometheus time series")
    return [(int(t),float(v)) for t,v in data["data"]["result"][0]["values"]]


def predict(samples, now, step=60, horizon=600):
    if step<=0 or horizon<=0:
        raise ValueError("invalid sampling window")
    # Eight reference points and four recent points, strictly as of now.
    points=sorted({t:v for t,v in samples if t<=now}.items())[-12:]
    unknown=dict(state="unknown",reason="insufficient, stale or discontinuous observations")
    if len(points)<12 or now-points[-1][0]>step*1.5:
        return unknown
    if any(abs(b[0]-a[0]-step)>step*.2 for a,b in zip(points,points[1:])):
        return unknown
    if any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=100 for _,v in points):
        return unknown
    values=[v for _,v in points]
    baseline=statistics.median(values[:8])
    noise=max(2,1.4826*statistics.median(abs(x-baseline) for x in values[:8]))
    z=min((x-baseline)/noise for x in values[-3:])
    # A one-sample spike is evidence to watch, never a forecast by itself.
    m=statistics.median
    ewma=values[0]
    for x in values[1:]:
        ewma=.4*x+.6*ewma
    delta=m(values[-3:])-m(values[-8:-3])
    change=delta>=max(12,3*noise)
    trend=points[-8:]
    slopes=[(b[1]-a[1])/(b[0]-a[0]) for i,a in enumerate(trend) for b in trend[i+1:]]
    slope=m(slopes)
    recent=(m(values[-2:])-m(values[-5:-3]))/(3*step)
    residual=m(abs(v-values[-1]+slope*(points[-1][0]-t)) for t,v in trend)
    plateau=recent<=max(.25/step,slope*.45)
    projected=values[-1]+slope*horizon
    eta=(95-values[-1])/slope if slope>0 and values[-1]<95 else None
    agreement=sum(x>0 for x in slopes)/len(slopes)
    confidence=round(agreement*max(0,1-residual/20),3)
    forecast=(not plateau and confidence>=.60 and eta is not None and eta<=horizon
              and projected>=95 and ewma>=42 and values[-1]>=50)
    sustained=min(values[-3:])>=90
    jump=change and min(values[-3:])>=88 and ewma>=75
    saturated=min(values[-2:])>=95
    if sustained or jump:
        confidence=max(confidence,.8)
    warning=forecast or sustained or jump
    return dict(state="saturated" if saturated else "warning" if warning else "normal",
                current=values[-1],anomaly=z>=3 and values[-1]>=60,robustZ=round(z,2),
                changePoint=change,ewma=round(ewma,3),plateau=plateau,
                confidence=confidence,clear=not warning and ewma<75 and max(values[-2:])<80,
                slopePerMinute=round(slope*60,3),forecastSeconds=round(eta) if forecast else None,
                sustained=sustained,observedAt=points[-1][0])


def risk(graph, node, observation, history):
    waves=graph.impact(node)
    affected=sum(len(w) for w in waves)
    single=node in graph.single_points()
    failures=sum(h.get("status",h.get("result")) in ("failed","timeout") for h in history)
    parts=dict(criticality=min(20,affected*4)+(10 if single else 0),history=min(15,failures*5))
    score=None
    if observation["state"]!="unknown":
        parts["telemetry"]=min(55,round(observation["current"]*.35)+
            12*int(observation["anomaly"])+10*int(observation["forecastSeconds"] is not None)+
            10*int(observation["sustained"]))
        score=sum(parts.values())
    return dict(node=node,observation=observation,score=score,factors=parts,
                pastFailures=failures,historyCount=len(history),impactWaves=waves,singlePoint=single)
