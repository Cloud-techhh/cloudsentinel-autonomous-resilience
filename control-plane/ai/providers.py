"""Provider transports. Only explicit configuration may select a remote fallback."""
import http.client
import json
import math
import os
import re
from dataclasses import dataclass
from typing import Protocol

import boto3
from botocore.config import Config

MODEL = "google.gemma-3-4b-it"


@dataclass(frozen=True)
class Limits:
    timeout: float
    retries: int
    output: int
    input_bytes: int = 8192

    def __post_init__(self):
        if not (0 < self.timeout <= 120 and 0 <= self.retries <= 2 and
                1 <= self.output <= 4096 and 1 <= self.input_bytes <= 32768):
            raise ValueError("invalid inference limits")


@dataclass(frozen=True)
class Completion:
    text: str
    inputs: int
    outputs: int
    complete: bool


class Provider(Protocol):
    name: str
    model: str
    limits: Limits
    rates: tuple[float, float] | None

    def generate(self, prompt: str) -> Completion: ...


class HTTPFailure(Exception):
    def __init__(self, status):
        self.status = status


def post(connection, path, payload, headers):
    # Direct connections only. Avoid redirects, proxy credentials and URL API keys.
    try:
        connection.request("POST", path, json.dumps(payload).encode(),
                           {"Content-Type":"application/json", **headers})
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPFailure(response.status)
        data = response.read(65537)
        if len(data) > 65536:
            raise ValueError("oversized response")
        return json.loads(data)
    finally:
        connection.close()


class Bedrock:
    name, model, rates = "bedrock", MODEL, (50/1000, 90/1000)

    def __init__(self, client=None, limits=Limits(8, 0, 600)):
        self.client, self.limits = client, limits

    def generate(self, prompt):
        client = self.client or boto3.client("bedrock-runtime", region_name="ap-south-1",
            config=Config(connect_timeout=min(2,self.limits.timeout), read_timeout=self.limits.timeout,
                          retries={"total_max_attempts":1}))
        r = client.converse(modelId=self.model, messages=[{"role":"user","content":[{"text":prompt}]}],
                            inferenceConfig={"maxTokens":self.limits.output,"temperature":0})
        blocks = r["output"]["message"]["content"]
        return Completion(blocks[0]["text"], r["usage"]["inputTokens"], r["usage"]["outputTokens"],
                          r["stopReason"]=="end_turn" and len(blocks)==1 and set(blocks[0])=={"text"})


class Gemini:
    name = "gemini"

    def __init__(self, model, limits=Limits(6, 1, 800), rates=None):
        if not re.fullmatch(r"gemini-[a-zA-Z0-9.-]+", model):
            raise ValueError("invalid Gemini model")
        if rates is not None and (len(rates)!=2 or any(not math.isfinite(x) or x<0 for x in rates)):
            raise ValueError("invalid prices")
        self.model, self.limits, self.rates = model, limits, rates

    def generate(self, prompt):
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise HTTPFailure(401)
        r = post(http.client.HTTPSConnection("generativelanguage.googleapis.com",timeout=self.limits.timeout),
                 f"/v1beta/models/{self.model}:generateContent",
                 {"contents":[{"role":"user","parts":[{"text":prompt}]}],
                  "generationConfig":{"temperature":0,"maxOutputTokens":self.limits.output,
                                      "responseMimeType":"application/json"}},
                 {"x-goog-api-key":key})
        c, u = r["candidates"][0], r["usageMetadata"]
        parts = c["content"]["parts"]
        return Completion(parts[0]["text"],u["promptTokenCount"],
                          u["candidatesTokenCount"]+u.get("thoughtsTokenCount",0),
                          c["finishReason"]=="STOP" and len(parts)==1 and set(parts[0])=={"text"})


class Ollama:
    name, rates = "ollama", (0, 0)

    def __init__(self, model, limits=Limits(30, 0, 600)):
        if not re.fullmatch(r"[a-zA-Z0-9_.:-]+", model) or "cloud" in model.lower():
            raise ValueError("local model required")
        self.model, self.limits = model, limits

    def generate(self, prompt):
        conn = lambda: http.client.HTTPConnection("127.0.0.1",11434,timeout=self.limits.timeout)
        info = post(conn(),"/api/show",{"model":self.model},{})
        if not info.get("model_info") or info.get("remote_host") or info.get("remote_model"):
            raise HTTPFailure(403)
        r = post(conn(),"/api/chat",{"model":self.model,"stream":False,"format":"json",
                 "messages":[{"role":"user","content":prompt}],
                 "options":{"temperature":0,"num_predict":self.limits.output}}, {})
        return Completion(r["message"]["content"],r["prompt_eval_count"],r["eval_count"],
                          r["done"] is True and r.get("done_reason")=="stop" and not r["message"].get("tool_calls"))


def configured():
    providers = []
    for name in dict.fromkeys(os.getenv("AI_PROVIDERS","bedrock").lower().split(",")):
        name = name.strip()
        if name not in ("bedrock","gemini","ollama"):
            raise ValueError("unknown provider")
        prefix = name.upper()+"_"
        def setting(key, default):
            return os.getenv(prefix+key, str(default))
        timeout,retries,tokens = {"bedrock":(8,0,600),"gemini":(6,1,800),"ollama":(30,0,600)}[name]
        limits = Limits(float(setting("TIMEOUT",timeout)),int(setting("RETRIES",retries)),
                        int(setting("MAX_TOKENS",tokens)),int(setting("INPUT_BYTES",8192)))
        if name == "bedrock":
            providers.append(Bedrock(limits=limits))
        elif name == "gemini":
            prices = setting("USD_PER_MILLION","")
            rates = tuple(map(float,prices.split(","))) if prices else None
            providers.append(Gemini(setting("MODEL",""),limits,rates))
        else:
            providers.append(Ollama(setting("MODEL",""),limits))
    return providers
