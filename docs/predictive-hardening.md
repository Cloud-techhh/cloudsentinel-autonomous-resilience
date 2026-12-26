# Advisory monitoring and Kind recovery

## Evaluation

Run `python -m scripts.compare_detection`. The original script and baseline
report are unchanged. Verify with `shasum -a 256 -c reports/hardening/original.sha256`.
The first iteration used a separate development series (98127). The final
held-out series uses seed 70199 and different generators from the original,
including acceleration and level-off before the cutoff. No thresholds were
adjusted after scoring that final split. All results are synthetic.

The detector combines an EWMA, rolling median and MAD, a median pairwise
slope, a recent slope check for plateaus, and a shift between recent and
reference medians. Confidence is a trend agreement and residual heuristic,
not a probability. Forecasting requires confidence at least 0.60. Two
consecutive saturated observations flag an ongoing impact. One isolated
spike does not. A clear requires EWMA below 75 and both latest readings
below 80. Missing or stale observations do not clear an episode. Twelve
consecutive samples are required, so low-frequency functions can stay unknown.

Classification uses the unchanged 95 percent threshold in the following
ten minutes, one decision per trace. Do not count abstentions as successes.
In the original set 34 of the 40 gaps preceded saturation. In the held-out
set 33 of 50 did. Recall including these as misses is 30/107 and 41/148.
Neither set meets both goals. The original jump traces have no precursor
and account for 40 misses. The original plateaus turn flat after cutoff,
producing 29 false positives. Detecting a sustained step after it starts
does not earn predictive credit. More independent leading signals such as
queue depth, arrival rates and capacity reservations, plus labeled operational
windows, are needed before any automation decision. Keep forecasts advisory.

## Proposed monitoring

The isolated terraform/monitoring root reuses the recovery bus. Run
`python3 package.py`, Terraform initialization, validation and planning there.
The five-minute scheduler is disabled. When enabled it monitors the named
EKS group's healthy workers via AWS read APIs. It persists current worker
and zone relationships, CPU statistics and risk with 14-day TTL. It does
not require Kubernetes access. Full topology and local Prometheus remain
in the existing local discovery command. The collector may publish only
the early-warning event type. The independent inbox stores the most recent
alert per resource and metric with a conditional timestamp check, hysteresis
and 30-minute cooldown. It does not call recovery or external messaging.
Snapshots retain intermediate observations. Expired TTL data may take time
to disappear. Review Lambda errors and event delivery before enabling.
No IAM grants for paid inference, Kubernetes changes, RDS or FIS are included.

At 730 hours per month, 8,760 invocations and two metrics per cycle imply
17,520 CloudWatch requests or about USD 0.18 at USD 0.01 per thousand.
At 256 MiB and 1–5 seconds per invocation, Lambda compute adds roughly
USD 0.04–0.18. Allow USD 0.25–0.50 per month for light activity including
small DynamoDB records, scheduling, events, logs and requests, before
credits and taxes. Estimates vary with workers, duration and event volume.
The disabled schedule has no polling cost.

## Recovery safety

Run only with a separate local kubeconfig for kind-cloudsentinel-local and
the cached test image. In a fresh test namespace run `sh app/heal-test/setup.sh`
then `python -m scripts.validate_kind_healing`. The test controller creates a
disposable readiness marker. The recovery service account has no exec or
direct delete grant. Kubernetes RBAC cannot filter eviction by label, so
keep the namespace exclusive to the fixture. The client checks controller
ownership, replica count, PDB, rollout status, endpoint, approval target,
expiry, and UID and resource version. Only one unready replica may be
evicted. Scaling is 2 to 3 with a guarded return to 2. An eviction is
irreversible. Kubernetes replaces the replica and any failed or ambiguous
replacement needs review. A forced verification timeout exercises scale
rollback. Concurrent changes block rollback.

The local runner consumes trusted test decisions separate from the incident.
It has no AWS adapter or forecast trigger. Approval fixtures are simulations,
not real human approvals. Never connect a caller-controlled approval callback.
The existing authenticated cloud controls are unchanged. The SQLite lease
serializes the local workload. Two consecutive failed attempts open the
circuit for five minutes. A reports/hardening/STOP file prevents further
actions at checkpoints, including rollback. Review the active workload
manually after an emergency stop. Audit chains are checked in the runner.
Use a protected CLOUDSENTINEL_AUDIT_SECRET for independent later verification.
This test used process-local signing unless an operator secret was provided.

## Single NAT exposure

Discovery found a shared NAT gateway in ap-south-1a serving two private
subnets. A gateway or AZ outage can interrupt outbound connectivity across
both subnets, including external image fetches. Existing in-cluster service
traffic may continue. This is a modeled risk, not a tested outage.

- Lowest dev cost: retain the single NAT and document the exposure. Monitor
  packet drops and port allocation errors, preserve image caches, and test
  egress dependencies locally.
- Reduce NAT traffic with S3 and DynamoDB gateway endpoints where applicable.
  Price interface endpoints per AZ before adding them. They do not restore
  arbitrary internet connectivity.
- Stronger availability: provision a NAT gateway per AZ and route each
  private subnet to its same-zone gateway. Mumbai prices from the AWS Pricing
  API were USD 0.056 per NAT hour plus USD 0.005 per public IPv4 hour.
  One additional public NAT costs about USD 44.53 per 730-hour month plus
  USD 0.056 per GB processed and applicable transfer charges. Same-AZ routing
  may reduce cross-zone charges. No network changes were made.

See [AWS NAT gateway guidance](https://docs.aws.amazon.com/vpc/latest/userguide/nat-gateway-basics.html)
and [VPC pricing](https://aws.amazon.com/vpc/pricing/).
