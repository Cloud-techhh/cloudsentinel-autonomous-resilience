"""Only normalized observations enter the local model. Never authorizes recovery."""
import json
import time
from http.client import HTTPException
from control_plane.ai.providers import Ollama, Limits, HTTPFailure
from control_plane.ai.advisor import validate
from control_plane.policy import evaluate_runbook


def advise(risk):
    obs=risk["observation"]
    if obs["state"] not in ("warning","saturated"):
        return None
    facts={k:obs[k] for k in ("current","slopePerMinute","forecastSeconds","anomaly","sustained")}
    facts.update(affected=sum(map(len,risk["impactWaves"])),priorFailures=risk["pastFailures"],
                 score=risk["score"],singlePoint=risk["singlePoint"])
    if any(v is not None and type(v) not in (int,float,bool) for v in facts.values()):
        raise ValueError("unexpected input")
    prompt="""Analyze utilization evidence. Forecast is seconds to 95 percent if slope holds.
No failure is confirmed. Output a JSON object only. Fill these fields from the data:
summary (one sentence including the current percentage and forecast seconds),
impact (possible downstream effect), causes (array of one object with cause as a
short description of the rise, confidence as a number from 0 to 1 and refs ["current"]),
gaps (array of one uncertainty string), recommendation (the ID "verify-health-endpoint"
or null), prevention (empty array). Use letters, spaces, digits, commas and periods
in prose. No commands. Current evidence follows.
""" + json.dumps(facts,allow_nan=False)
    model=Ollama("qwen3:4b-instruct-2507-q4_K_M",Limits(90,0,500))
    start=time.monotonic()
    try:
        answer=model.generate(prompt)
        if not answer.complete or answer.outputs>model.limits.output:
            raise ValueError("truncated")
        result=validate(answer.text,{"current":{"signal":"health-failure"}})
        book=result["analysis"]["recommended_action"]
        if book not in ("verify-replicas","verify-health-endpoint") or not evaluate_runbook(book).allowed:
            raise ValueError("recommendation outside prevention policy")
        return dict(status="advisory",summary=result["postmortem"],check=book,
                    uncertainty=result["uncertainty"],executionAuthorized=False,
                    model=model.model,inputTokens=answer.inputs,outputTokens=answer.outputs,
                    latencyMs=round((time.monotonic()-start)*1000))
    except (HTTPFailure,HTTPException,OSError,TypeError,ValueError,KeyError,IndexError,AttributeError):
        return dict(status="fallback",check=None,executionAuthorized=False)
