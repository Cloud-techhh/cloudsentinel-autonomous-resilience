# CloudSentinel PostgreSQL recovery drill

From the project root use the control-plane test environment and an already
cached postgres:16-alpine Docker image. The drill refuses to pull images.
It uses unique disposable containers, no ports and no network, and local
Unix sockets with test-only trust authentication. No existing database is used.

```sh
python -m control_plane.recovery.postgres --simulate-approvals
python -m scripts.verify_dr_evidence reports/dr/csdr-3388118f7c4b
python -m scripts.dr_analysis reports/dr/csdr-3388118f7c4b
```

Replace the evidence directory with the printed run directory for a new drill.
The approval flag simulates the reviewer for local testing only. Without it,
the runner rejects the failure before starting containers. Creating reports/dr/STOP
blocks work at the next guard, including new writes and promotion. An in-flight
process may complete first. Cleanup removes the drill's containers and volumes,
including physical backup files. This is a validation harness, not a durable
backup service. Retain the JSONL ledger, audit JSON, local SQLite incident
and graph snapshot, report and advisory. Audit signatures are checked in
process. Use a protected persistent audit secret for independent later signature
verification. The evidence checker verifies row hashes, timing and record counts.

## Measurement contract

The writer appends balanced debit and credit legs in one transaction. The
external ledger is fsynced after SQL commit and records PostgreSQL's commit
time. A background writer overlaps the physical backup and WAL archiving.
The drill forces WAL switches for two named restore points. It quiesces
the generator and checks all acknowledged writes immediately before the
container crash. It does not exercise a crash between commit and ledger fsync.
An independent durable ledger on a different failure domain is necessary in
production. The database and writer share one Mac in this drill.

RTO starts immediately before Docker KILL and ends after restore, external
reconciliation, a new committed transfer and successful consistency checks.
RPO is the age at failure of the last committed transfer included by PITR.
Host and VM clock offsets affect subsecond precision. Commit gap is the
difference between the last original and last restored PostgreSQL commits.
The readiness heuristic combines backup freshness over 24 hours with verified
backup, consistency and RPO checks. It is not a recovery probability. The
resilience score uses a single successful post-recovery write probe. It is
not a continuous availability measurement. Failback uses a separately verified
reseed, quiescing and fencing the temporary writer before starting a clean
primary. It is not a DNS or application endpoint cutover.

The latest run is csdr-3388118f7c4b. A prior successful run used a shorter
promoted workload. An earlier development attempt stopped on an audit timestamp
field collision, fixed before both successful drills. The first AI response
failed schema validation. The corrected prompt produced an advisory accepted by
the existing validator. The AI cannot request execution or receive raw rows.

## Proposed AWS workflow

The separate terraform/dr root selects only the named dev VPC and two private
subnets. Build dr.zip with package.py using the existing recovery worker.zip.
The plan provisions a new isolated Single-AZ PostgreSQL instance, seven-day
automated backups and a separate Standard workflow. No inbound SQL access or
traffic switch is configured. No rule accepts predictive alerts as approval.
RESTORE_ENABLED is false and the initial IAM policy omits the restore grant.

The state machine derives a csdr-prefixed incident ID from the execution name.
The dedicated gate uses the existing DynamoDB claim, control and history
contract. A separately approved future deployment must enable restoration.
The existing IAM-authenticated operator endpoint accepts approved, denied or
stop decisions bound to the incident and execution. The gate requires a fresh
restorable point within 60 seconds and a conditional restore intent, targets
one fixed private candidate, and never overwrites or deletes an existing DB.
A lost response requires review. A stop prevents new operations at checkpoints
but cannot cancel an RDS restore already accepted by AWS. A candidate can
continue to incur costs. The 30-minute polling deadline is an operational
limit, not the 300-second recovery objective. An available candidate remains
quarantined for independent transaction verification. No automatic AWS failover
or failback is authorized. Before any AWS trial, provision a separate approved
test client and durable ledger path, confirm candidate access and cleanup,
and evaluate whether the RPO requires synchronous replication or a warm standby.

Mumbai rates are recorded in reports/dr/pricing.json. At 730 hours, compute
costs USD 15.33, 20 GB gp3 costs USD 2.62 and a managed secret costs USD 0.40.
Excess backups, burst credits, transfer, additional restores and workflow usage
are separate. The RDS backup cadence can miss a one-minute RPO. See
[AWS RDS point-in-time recovery](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html).
