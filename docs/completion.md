# CloudSentinel completion report

26 December 2026 · Development environment · Mumbai

**Local validation passed. Cloud deployment is on hold.** The AWS operator identity and region were verified read-only. No AWS resource mutation, signing change, new recurring invocation or recovery action was performed.

## Independent decisions required

These are technical findings for the infrastructure owner and independent security reviewer. No acceptance is recorded here. All four scanner rules remain active. The scan reflects source configuration. Read-only EKS and EC2 observations below describe the live environment at review time.

| Finding | Observed exposure and controls | Recommended disposition |
| --- | --- | --- |
| AWS-0039 · High | The active cluster runs Kubernetes 1.37 without an explicit customer-managed encryption configuration. [EKS default envelope encryption](https://docs.aws.amazon.com/eks/latest/userguide/envelope-encryption.html) covers Kubernetes API data on 1.28 and later. | False positive for unencrypted Kubernetes Secrets. Confirm the service-managed control meets policy. Customer control of the key is a separate requirement. This assessment excludes node disks and application data. |
| AWS-0040 · Critical | Both API endpoints are enabled. One IPv4 /32 is allowed on the public endpoint. Network access alone grants no Kubernetes permissions. A compromised or reassigned egress address remains a risk. | True positive for public reachability from that address. Verify ownership, expiry and periodic review of the exception. Require tested private administrator and emergency access before disabling public connectivity. |
| AWS-0164 · High · ap-south-1a | Auto-assignment is enabled. The single interface observed belonged to a NAT gateway. Neither cluster nor worker group selected this subnet. | True positive for future launches. A public address increases exposure where routing and security rules also permit traffic. Review launch dependencies before disabling assignment. |
| AWS-0164 · High · ap-south-1b | Auto-assignment is enabled. No interfaces were observed. Cluster and workers use other subnets. | True positive for future launches. Absence of current interfaces does not prevent future exposure. Apply the same review independently. |

The local EKS module now rejects empty lists, malformed input, broader networks and IPv6 entries for this IPv4-only operator boundary. Six isolated input checks passed. It still permits multiple individual addresses, so reviewers must check each address and control changes to the list. No public endpoint or routing change was made. The [subnet patch](review/subnet-defaults.patch) is for separate review only. It passed a dry application check. It is outside the approved monitoring plan. Review NAT, load balancer and launch dependencies first.

Independent sign-off should identify each rule and affected resource, decision, evidence, approving identity, date, expiry, owner and remediation or recheck date. Require auditable disposition in the release gate. No repository-wide suppression is appropriate.

## Release decision

The original binary, both packages and Terraform files match their checksums. A fresh read-only plan matched all four comparison fields with no reported resource drift. See the comparison. The proposal creates a deletion-protected on-demand incident table with TTL and updates the collector Lambda and inline policy. No replacement or deletion is planned. The existing schedule stays unchanged.

The policy limits new GetItem and PutItem permissions to the exact table with a required live partition key. It adds no scan, delete, dashboard access, signing or remediation authority. The dashboard has a separate opt-in Query path. Actual enforcement still requires deployed validation. The [release procedure](deployment.md) covers refresh and rollback. After approval verify two scheduled intervals, observed timestamps, duplicate suppression, lifecycle transitions, least privilege, dashboard reads and a final zero-change plan. Do not inject fixtures into the live partition.

The modeled incremental cost is approximately **$0.28 per month** for two workers. No new deployment cost was incurred. Existing AWS usage, on-demand reads and GitHub runner billing are outside that estimate. The unchanged preflight comparison cannot establish post-deployment drift, history persistence or schedule success.

## Test evidence

- 233 tests passed with disposable TLS PostgreSQL. The sanitized sources also passed with private records temporarily supplied in an isolated directory.
- All nine views passed in Chromium at 1440×980 and 390×844. Keyboard graph selection, filters, simulated approval and verified recovery passed without external browser requests.
- Collector ZIP checks, lifecycle and deduplication use local Moto. They provide no proof of live DynamoDB access. Benchmark, inactive DR and offline signature checks passed. See [CI evidence](ci.md).
- Historical EKS recovery took 12.752 seconds with zero failures across 18 requests. The historical local PostgreSQL exercise measured 1.089622 seconds RTO and 1.441683 seconds RPO. The dashboard rehearsal models 38 seconds. Held-out recall of 35.65% misses the 80% target. Predictive output remains advisory.

## Repository custody and release blockers

This repository contains the sanitized source export. The original operator workspace stays separate. Consult the Actions tab for hosted checks. Release requires independent security disposition and protected evidence verification.

From the original operator checkout use `python scripts/publication.py ../fresh-review` with Python 3.13+ to generate a new review directory. Review its entire file list before staging. The export replaces operational identifiers, includes selected de-identified and synthetic fixtures, and excludes state, plans, private history, database files, raw inventory, screenshots and operational configuration values. It is for code review and local simulation only. Never deploy placeholder identities.

Two Gitleaks alerts matched oldKey and newKey in the synthetic rotation fixture. Both values match SHA-256 of the respective public DER keys. A third alert in private discovery evidence was excluded with the entire inventory. No secrets were identified in the reviewed export. Scanning cannot attest to unseen remote history. Keep legacy evidence checks mandatory in a protected checkout. A bare public checkout lacks the two byte-identical historical inputs. Its custody gate must stay closed. Never expose that material to pull-request code or commit it to satisfy CI.

Production signing custody, restricted cluster operations, paid inference, live restoration and fault injection remain deferred. The cancelled drill remains inactive.
