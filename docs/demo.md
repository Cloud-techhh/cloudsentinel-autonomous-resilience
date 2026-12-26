# Local operator rehearsal

Run the dashboard using the repository setup instructions. The scenario is process-local, so use a single backend process. Start a rehearsal, inspect the simulated crash loop and recommendation, then choose approve, deny or stop within 120 seconds. Deny and stop leave the replicas untouched. Approval is a simulated operator decision for this incident only. It never authorizes a cloud action. The synchronous in-memory replacement cannot be interrupted after approval. The runner checks expiry at its safety checkpoints.

For a terminal-only demonstration, run from the repository root in the project Python environment.

```sh
python -B - <<'PY'
import json
from control_plane.simulation.operations_demo import OperationsDemo

demo = OperationsDemo()
try:
    incident = demo.start()
    print(json.dumps(incident, indent=2))
    decision = input("Local decision (approve/deny/stop) ").strip()
    print(json.dumps(demo.decide(incident["incidentId"], decision), indent=2))
finally:
    demo.close()
PY
```

Three fixture samples produce a CrashLoopBackOff classification. The classifier checks the dependency graph and selects one unhealthy replica. The existing Healer checks policy, approval, lease, circuit breaker and survivor count. A temporary SQLite file holds its local signed audit chain until process exit. The adapter only changes an in-memory pod map. A successful run requires a new healthy replica and a valid audit chain. Concurrent decisions, expiry, incorrect identifiers and repeat approvals fail closed.

The chaos simulator supplies a **modeled** 38-second recovery interval starting at approval, 100 modeled requests and zero failures. The shared verifier and scorer check two ready replicas, the endpoint and a 60-second objective. This scenario excludes operator delay. It does not measure AWS availability or cluster recovery. Stateless RPO is N/A.

The PostgreSQL panel uses the existing evidence verifier on a temporary copy of the historical local synthetic drill in `reports/dr/csdr-3388118f7c4b`. It checks transfer continuity, checksums across seven phases, replay counts and recovery timing. Missing or inconsistent artifacts yield unavailable. This check cannot authenticate the original operator or reproduce the drill. No database process is started.

Run the local integration tests with `python -B -m unittest -v tests.test_operations_demo`.

## Reproduce the browser checks

Start the loopback server from the README with both optional AWS read switches unset. In a second terminal activate the same virtual environment, install Playwright and Chromium as described in [CI](ci.md), then run `python scripts/check_dashboard.py`. Use a fresh single-worker session. The script approves local simulations at desktop and mobile sizes. Inspect the nine views, graph selection, filters and recovery confirmation in its JSON result. The publication copy deliberately displays unavailable for private drill evidence. Never substitute synthetic success for missing evidence.
