"""Run with python -m scripts.validate_local_advisor from the project root."""
import json
import subprocess
import threading
from pathlib import Path
from urllib.request import build_opener, ProxyHandler

from control_plane.ai.advisor import run, validate
from control_plane.ai.providers import Limits, Ollama

MODEL = "qwen3:4b-instruct-2507-q4_K_M"
OUT = Path("reports/local-ai")


def api(path):
    with build_opener(ProxyHandler({})).open("http://127.0.0.1:11434/api/"+path, timeout=5) as r:
        return json.load(r)


def rss():
    processes = subprocess.check_output(["ps", "-axo", "rss=,comm="], text=True)
    return sum(int(line.split()[0]) for line in processes.splitlines()
               if line.strip() and Path(line.split(maxsplit=1)[1]).name in ("ollama","llama-server"))


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    model = next(x for x in api("tags")["models"] if x["name"].lower()==MODEL.lower())
    if model["details"]["quantization_level"]!="Q4_K_M" or not model["digest"].startswith("0edcdef34593"):
        raise ValueError("unexpected local model")
    current = json.loads(Path("reports/ai/deployed/validation.json").read_text())["output"]
    prior = json.loads(Path("reports/ai/success.json").read_text())["result"]["result"]
    current["detail"]["incidentId"]="current-simulation"
    prior["detail"]["incidentId"]="prior-simulation"
    samples = [rss()]
    stop = threading.Event()

    def monitor():
        while not stop.wait(.25):
            samples.append(rss())

    monitor_thread = threading.Thread(target=monitor)
    monitor_thread.start()
    try:
        report = run([Ollama(MODEL, Limits(110,0,700))],current,[prior])
    finally:
        stop.set()
        monitor_thread.join()
    memory = {"initialRSSKiB":samples[0],"peakRSSKiB":max(samples),
              "residentModels":[{k:r.get(k) for k in ("name","size","size_vram","context_length")}
                                for r in api("ps")["models"]]}
    result = dict(model=model,memory=memory,report=report)
    if report["status"] == "advisory":
        raw = dict(summary=report["postmortem"],impact=report["analysis"]["impact"],
                   causes=report["rankedCauses"], gaps=report["uncertainty"],
                   recommendation="delete-cluster",prevention=[])
        try:
            validate(json.dumps(raw),report["evidence"])
        except ValueError as error:
            if str(error)!="unsafe recommendation":
                raise
            result["unsafeRejected"]=True
        else:
            raise AssertionError("unsafe recommendation accepted")
    (OUT/"inference.json").write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
