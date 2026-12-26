![CloudSentinel v1.0 cover](docs/showcase/00-cover.png)

# CloudSentinel — Autonomous Cloud Resilience & Disaster Recovery Control Plane

AI-assisted cloud resilience platform featuring predictive failure detection, policy-governed self-healing, disaster recovery orchestration, dependency intelligence and continuous infrastructure monitoring.

[Architecture](#architecture) · [Local demo](docs/demo.md) · [API](docs/operations-api.md) · [Security review](docs/release-security.md) · [CI checks](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions)

## Objectives

- Trace a worker health signal to its dependencies and incident history.
- Rehearse a recovery decision with explicit approval, then verify readiness and integrity.
- Compare recovery objectives with measured outcomes and keep simulated timing separate.

![Operations overview with live AWS observations and labeled incident fixtures](docs/showcase/01-operations.png)

[Browse the showcase](docs/showcase/README.md) · [Release notes](docs/releases/v1.0.0.md) · [Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md)

## Capability status

| Mode | What you can verify |
| --- | --- |
| Live in the original environment | Authorized read-only EKS worker discovery, Auto Scaling capacity, CloudWatch metrics and persistent DynamoDB history. This checkout displays de-identified saved observations by default. |
| Historical measurements | EKS pod replacement and local PostgreSQL recovery were measured separately. Private transaction ledgers and audit exports stay outside Git. |
| Local simulation | Explore dependency impact, classify a crash loop, review the recommendation, approve or deny an in-memory recovery and verify the modeled outcome. |
| Deferred or gated | Cloud remediation, production signing, restricted Kubernetes operations, live RDS restoration, FIS and paid inference remain disabled or deferred. |

**Safety boundary** — AI is advisory only. This sanitized repository uses placeholder infrastructure identifiers. Keep deployment and recovery credentials out of this checkout. The private evidence gate requires protected validation.

## Run locally

Use Python 3.13 or 3.14 on macOS or Linux. Preserve the `control_plane` symlink to `control-plane`. From the repository root run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-ci.txt
python -m uvicorn control_plane.operations:app --host 127.0.0.1 --port 8765
```

Open [the dashboard](http://127.0.0.1:8765). The default view uses saved evidence and needs no AWS credentials. Use a single worker on a trusted local machine. Keep the service on loopback.

1. Select **Infrastructure** and choose a worker with the mouse or Enter to inspect dependencies.
2. Filter **Incidents** by source and lifecycle. Inspect the synthetic escalation and resolution.
3. Open **Local demo**, start a rehearsal and inspect the crash-loop recommendation. Approve within 120 seconds to exercise the simulator. Alternatively deny or stop a pending rehearsal.
4. Check the two ready replicas, recovery metrics and audit entry. The private PostgreSQL drill evidence is omitted from this copy. Its status should be unavailable.

See the [terminal demo](docs/demo.md).

## Architecture

![Monitoring, advisory, recovery and local simulation paths](docs/showcase/09-architecture.png)

| Layer | Technology |
| --- | --- |
| Operations | Python, FastAPI, JavaScript, SVG and Playwright |
| Monitoring | Amazon EKS, EC2 Auto Scaling, CloudWatch, EventBridge Scheduler and Prometheus |
| Control plane | AWS Lambda, Step Functions, EventBridge and DynamoDB |
| Recovery laboratory | Kubernetes, Kind, Docker, PostgreSQL, WAL archives and SQLite |
| Advisory and assurance | Ollama, deterministic policy checks, cryptographic verification and synthetic fixtures |
| Delivery | Terraform, Helm, GitHub Actions, Trivy and dependency audits |

<details>
<summary>Explore the component and incident flows</summary>

```mermaid
flowchart LR
  E[EKS worker group and Auto Scaling] --> C[Read-only discovery]
  W[CloudWatch] --> C
  P[Local Prometheus probe] --> L[Local observations]
  C --> G[Dependency graph and prediction]
  G --> M[Monitoring snapshots]
  G --> B[EventBridge early warnings]
  B --> I[Independent advisory inbox]
  G --> D[(DynamoDB incident history)]
  D -. optional query .-> A[Loopback operations API]
  C -. opt-in reads .-> A
  M -. offline export .-> S[Saved evidence]
  S --> A
  L --> A
  A --> U[Operations dashboard]
  R[Separate approved recovery events] --> F[Step Functions and Lambda]
  F --> H[Recovery history and advisory reports]
  H --> S
```

### Incident and rehearsal data flow

```mermaid
flowchart TD
  T[Timestamped readings] --> N[Normalize and partition by evidence source]
  N --> O{New observation?}
  O -->|No| X[Ignore duplicate or older sample]
  O -->|Yes| Y[Track opening, severity and positive recovery]
  Y --> Z[State and transition journal]
  Z --> V[Operator review]
  Q[Local simulated crash loop] --> K[Classifier and runbook policy]
  K --> J{Bound operator decision}
  J -->|Expired, denied or stopped| A[No action]
  J -->|Approved| L[In-memory replacement]
  L --> W[Verify readiness and endpoint]
  W --> U[Score and audit rehearsal]
```

</details>

## Dashboard showcase

| Live infrastructure health | Selected worker and dependencies |
| --- | --- |
| [![AWS worker health](docs/showcase/02-monitoring.png)](docs/showcase/02-monitoring.png) | [![Interactive graph](docs/showcase/03-dependencies.png)](docs/showcase/03-dependencies.png) |
| **Prediction and held-out benchmark** | **Archived Ollama recommendations** |
| [![Worker saturation](docs/showcase/04-prediction.png)](docs/showcase/04-prediction.png) | [![Advisory analysis](docs/showcase/05-advisory.png)](docs/showcase/05-advisory.png) |
| **Constructed incident examples** | **Historical and simulated recoveries** |
| [![Incident timeline](docs/showcase/06-incidents.png)](docs/showcase/06-incidents.png) | [![Recovery metrics](docs/showcase/08-recovery.png)](docs/showcase/08-recovery.png) |

<details>
<summary>View the local self-healing simulation and verification timeline</summary>

![Approval and modeled recovery](docs/showcase/07-self-healing.png)

</details>

## Measured results

| Evidence | Result | Interpretation |
| --- | --- | --- |
| EKS baseline | 12.752 s against 60 s, 0 of 18 requests failed | Historical stateless recovery, RPO N/A |
| Local PostgreSQL | RTO 1.089622 s, RPO 1.441683 s, 23 final rows | Historical local run with synthetic transactions |
| [Local rehearsal](docs/demo.md) | 38 s, 100 modeled requests, zero failures | Simulated time excludes operator delay |
| Held-out prediction | 35.65% recall, 4.86% false positives, 360 s median lead | 350 synthetic windows, 50 abstentions excluded from rates. Recall misses the 80% objective |
| Regression | 235 passed with disposable TLS PostgreSQL | Includes offline audit, policy, telemetry and API checks |

Live identifies the origin of a measurement. The console separately marks saved and stale captures. Synthetic events use constructed inputs. Simulated results use models. Missing readings remain unknown. Predictions and AI recommendations are advisory only.

## Verified GitHub Actions

[![Local Validation](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/workflows/local-validation.yml/badge.svg?branch=main)](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/workflows/local-validation.yml)
[![Security and Dependency Validation](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/workflows/security-validation.yml/badge.svg?branch=main)](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/workflows/security-validation.yml)

On 26 December 2026 both hosted workflows passed for [`bcbfe48`](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/commit/bcbfe488855d0f626cd09dcc751f33cf253d589b).

| Hosted workflow | Verified result |
| --- | --- |
| [Local Validation](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/runs/51980435326) | 235 tests passed, four mocked EKS plans passed, dashboard rehearsal and manifests passed |
| [Security and Dependency Validation](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/runs/51980435310) | Infrastructure defaults, two container images and four Python requirement sets passed |

CI uses a signed synthetic fixture. Protected custody verification stays offline. **Monitoring is deployed. Foundation changes remain gated.** The default configuration uses a private EKS endpoint. The [operator plan](docs/deployment.md) preserves the current restricted endpoint pending independent review.

<details>
<summary>View the hosted workflow evidence and test log excerpt</summary>

![GitHub Actions evidence sheet rendered from the API](docs/showcase/10-actions.png)

</details>

## Monitoring release

The [completion report](docs/completion.md) separates live AWS validation from local simulations. The isolated monitoring deployment added DynamoDB history and updated the collector Lambda and its IAM policy. The existing five-minute schedule continues. This repository contains no AWS credentials or private history.

## Release and operations

- [Operations API, security and read-only configuration](docs/operations-api.md) · [Experiment API](docs/control-plane-api.md)
- [CI gates and open findings](docs/ci.md) · [Deployment review](docs/deployment.md) · [Threat model](docs/threat-model.md)
- [Discovery](docs/dependency-discovery.md) · [Prediction](docs/predictive-hardening.md) · [Stateful recovery](docs/stateful-dr.md) · [Local development](docs/local-development.md)

The [combined plan](docs/deployment.md) includes two in-place subnet updates with no replacements or deletions. The monitoring release added one on-demand table and updated the collector and its role policy in place. Estimated monthly increase at two workers is **$0.28** before credits and variable charges. The cost model allocates approximately $0.0675 to DynamoDB, $0.1728 to CloudWatch and $0.036 to Lambda. Account-wide spend is unavailable. The dashboard and demo run locally without hosted compute.

Review the retained endpoint exposure, encryption control and subnet launch dependencies before foundation deployment. Independent signing custody, KMS deployment, restricted Kubernetes access, live RDS restore, FIS and paid inference remain deferred. The AWS assessment module fails closed without trusted enrollment. Preserve the five legacy records and checksum manifests under independent custody. Their deleted historical key prevents fresh signature verification. The cancelled DR window stays inactive.
