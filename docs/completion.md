# CloudSentinel completion report

26 December 2026 · Development environment · Mumbai

**Monitoring released and verified. Foundation deferred.** The operator used the independent monitoring state and a full untargeted plan. [Scope and costs](deployment.md) are documented separately. The two EKS findings remain open and require independent disposition before the foundation release.

## Monitoring release evidence

| Check | Result |
| --- | --- |
| Scope | One on-demand DynamoDB table created, collector Lambda and inline policy updated in place. No deletes or replacements |
| Scheduled collection | CloudWatch recorded the updated collector at 17:09:27 UTC on 26 December 2026. The snapshot and history agreed on 5 live series |
| Worker telemetry | 100% healthy capacity at the observed interval. All five series were healthy |
| Persistence | 5 state records checked for retention. The live event query returned 0 transitions |
| Deduplication | The read-only check presented 5 persisted observations again. All returned duplicate before a write was needed |
| Dashboard | The loopback API retrieved fresh AWS telemetry and matched DynamoDB state and event queries against the schema |
| Stack drift | Full monitoring refresh returned exit code 0. Foundation was outside the release |
| Security | Active table, on-demand capacity, default AWS-owned encryption at rest, deletion protection and TTL enabled. Both Lambda package hashes matched |
| Tests | 235 local tests passed after deployment. Protected historical custody verification passed separately |

No live failure was induced. Transition history is populated on opening, severity changes and resolution. Healthy observations can persist as state without generating incident events. Lifecycle and concurrent-write assertions used isolated local fixtures. No test incidents were inserted into live history. The dashboard used an existing authorized identity for the check. Live reads remain opt-in.

The new table grant permits only GetItem and PutItem with a required live partition key. Active incidents have no expiry. Inactive state expires after 14 days and transitions after 90 days, subject to asynchronous TTL deletion. No additional dashboard grants or Kubernetes permissions were created.

Estimated incremental cost is **$0.28 per month** at two workers, before credits and variable usage. This is a forecast. Billing totals were not measured. No foundation infrastructure was applied.

## Independent decisions required

These are technical findings for the infrastructure owner and independent security reviewer. No acceptance is recorded here. The initial four findings are documented below with their live disposition. The scan reflects source configuration. Read-only EKS and EC2 observations below describe the live environment at review time.

| Finding | Observed exposure and controls | Recommended disposition |
| --- | --- | --- |
| AWS-0039 · High | The active cluster runs Kubernetes 1.37 without an explicit customer-managed encryption configuration. [EKS default envelope encryption](https://docs.aws.amazon.com/eks/latest/userguide/envelope-encryption.html) covers Kubernetes API data on 1.28 and later. | False positive for unencrypted Kubernetes Secrets. Confirm the service-managed control meets policy. Customer control of the key is a separate requirement. This assessment excludes node disks and application data. |
| AWS-0040 · Critical | Both API endpoints are enabled. One IPv4 /32 is allowed on the public endpoint. Network access alone grants no Kubernetes permissions. A compromised or reassigned egress address remains a risk. | True positive for public reachability from that address. Verify ownership, expiry and periodic review of the exception. Require tested private administrator and emergency access before disabling public connectivity. |
| AWS-0164 · High · ap-south-1a | Auto-assignment is enabled. The single interface observed belonged to a NAT gateway. Neither cluster nor worker group selected this subnet. | True positive for future launches. A public address increases exposure where routing and security rules also permit traffic. Review launch dependencies before disabling assignment. |
| AWS-0164 · High · ap-south-1b | Auto-assignment is enabled. No interfaces were observed. Cluster and workers use other subnets. | True positive for future launches. Absence of current interfaces does not prevent future exposure. Apply the same review independently. |

The [consolidated plan](deployment.md) covers both remediated subnet definitions and the separate monitoring release. Seven boundary checks and four mocked EKS plans validate the source controls. The hosted scan assesses the private default. The retained live operator path requires independent disposition of AWS-0040 and AWS-0041. Both were reproduced with explicit operator inputs. See [CI](ci.md) for the scoped encryption false-positive review.

Independent sign-off should identify each rule and affected resource, decision, evidence, approving identity, date, expiry, owner and remediation or recheck date. Require auditable disposition in the release gate. No repository-wide suppression is appropriate.

## Test evidence

- 235 tests passed locally with disposable TLS PostgreSQL and synthetic evidence.
- All nine views passed in Chromium at 1440×980 and 390×844. Keyboard graph selection, filters, simulated approval and verified recovery passed without external browser requests.
- Collector ZIP checks, lifecycle and deduplication use local Moto. They provide no proof of live DynamoDB access. Benchmark, inactive DR and offline signature checks passed. See [CI evidence](ci.md).
- Historical EKS recovery took 12.752 seconds with zero failures across 18 requests. The historical local PostgreSQL exercise measured 1.089622 seconds RTO and 1.441683 seconds RPO. The dashboard rehearsal models 38 seconds. Held-out recall of 35.65% misses the 80% target. Predictive output remains advisory.

## Repository custody and release blockers

This repository contains the sanitized source export. The original operator workspace stays separate. Consult the Actions tab for hosted checks. Foundation release requires independent security disposition and protected evidence verification.

From the original operator checkout use `python scripts/publication.py ../fresh-review` with Python 3.13+ to generate a new review directory. Review its entire file list before staging. The export replaces operational identifiers, includes selected de-identified and synthetic fixtures, and excludes state, plans, private history, database files, raw inventory, screenshots and operational configuration values. It is for code review and local simulation only. Never deploy placeholder identities.

Two Gitleaks alerts matched oldKey and newKey in the synthetic rotation fixture. Both values match SHA-256 of the respective public DER keys. A third alert in private discovery evidence was excluded with the entire inventory. No secrets were identified in the reviewed export. Scanning cannot attest to unseen remote history. Keep legacy evidence checks mandatory in a protected checkout. Hosted validation uses synthetic inputs. Protected release validation requires the two original historical inputs. Never expose that material to pull-request code or commit it to satisfy CI.

Production signing custody, restricted cluster operations, paid inference, live restoration and fault injection remain deferred. The cancelled drill remains inactive.
