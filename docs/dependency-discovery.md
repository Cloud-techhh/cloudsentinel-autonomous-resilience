# Read-only dependency and risk snapshots

Use the existing orchestration test environment from the project root.

```sh
python -m scripts.discover_dependencies
python -m scripts.evaluate_warnings --local-ai
python -m unittest tests.test_discovery
```

The first command verifies the dev identity, reads the Mumbai environment and
local Prometheus, then writes reports/discovery/inventory.json and
reports/discovery/observations.sqlite. Run periodically for repeated snapshots.
The optional --local-ai switch uses the existing local Ollama adapter only.
The second command is an offline synthetic benchmark with optional localhost
inference. No command publishes events or executes a recovery. Treat inventory
and SQLite data as internal infrastructure metadata. No raw Kubernetes specs,
function configuration values or database credentials are saved.

## Scope and assumptions

Discovery is scoped to the dev cluster, its VPC and the named default-namespace
test deployment and Service, plus the named recovery stack. The local
Prometheus scrape target is separate from EKS. RDS requires the project
prefix and matching VPC. Only exact database hostname references in DB_HOST,
DATABASE_HOST or PGHOST are joined. Secret references and unobserved network
flows are not inferred. Missing permissions and incomplete collections appear
under graph.gaps. The inventory is a point-in-time sample, not a traffic trace.

Edges point from a consumer to a dependency. Context edges are excluded from
outage propagation. A named alternative group survives while any member remains.
Graph.impact returns successive outage waves to a fixed point. Boundary nodes
represent observed capabilities. Single points require an explicit vulnerability
such as one ready replica or one NAT route. A NAT outage affects internet egress,
not necessarily workload health. AZ and NAT findings can describe the same path.
No workloads were disrupted.

## Metrics and scoring

The last twelve consecutive percentage samples are evaluated as of the snapshot.
A robust median and median absolute deviation over eight historical points
provide an anomaly baseline. Three elevated samples are required for a level
alert. A six-point trend estimates time to 95 percent when the slope, current
level and fit meet the configured limits. A forecast is conditional on the slope
continuing. Missing, stale or invalid series abstain. Five-minute AWS periods
and one-minute Prometheus periods have different effective history lengths.
CPU, Lambda duration relative to timeout and scrape reachability are proxies,
not predictions of service failure.

The heuristic score includes up to 55 utilization and anomaly points, 30
dependency points and 15 prior-failure points. The node history looks up up to
eight prior synthetic results per signal through prior-results. It is workload
context, not proof of host faults. No matching host history is assigned to
local scrape metrics or unrelated resources. Unknown telemetry yields no
composite score. Scores are not calibrated probabilities.

Snapshots and warning episodes persist transactionally. The first warning
opens an episode. Subsequent elevated samples and missing data do not reopen it.
A normal observation rearms it. A stable incident ID allows replay deduplication.
The publisher accepts an injected EventBridge client and is never started
automatically. The early warning type stays separate from recovery. An explicit
simulation maps it to the existing approval-gated health-failure route. The
synthetic replay timestamps identify the replay, not an observed production
failure. Only the AWS pattern tester was used. Automatic delivery of raw warnings
would require a consumer. No new infrastructure is needed for local operation.

## Evaluation

Seed 407 produces 40 independent traces per family. At a single cutoff only
the preceding observations are available. A positive outcome means at least
one utilization observation reaches 95 percent in the next ten minutes.
The labels do not assert an outage. Lead time runs from the decision to the
first threshold crossing for true positives. Accuracy, recall and false-positive
rate omit abstentions. The report includes missed crossings among abstentions.
Stable loads, isolated spikes, ramps, plateaus, abrupt jumps, slow drift and
missing measurements are deliberately represented. This is a synthetic stress
test and cannot estimate real-world reliability. The cascade fixture is a
separate graph test. Use independent real incident labels before enabling
automated responses.
