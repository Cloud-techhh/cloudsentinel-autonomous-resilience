# Showcase · v1.0.0

The eight dashboard images are browser captures of the running CloudSentinel application on 26 December 2026. The protected operator workspace supplied live, read-only AWS data. A local rehearsal changed only in-memory replicas. The publication checkout defaults to saved data.

| Asset | Source and interpretation |
| --- | --- |
| [Cover](00-cover.png) | Generated promotional artwork. It depicts no operational result. |
| [Operations overview](01-operations.png) | Live worker metrics above synthetic and simulated incident examples. |
| [Infrastructure monitoring](02-monitoring.png) | AWS node group and EC2 measurements. The final Prometheus row is a separate local probe. |
| [Dependency graph](03-dependencies.png) | A worker selected in the interactive graph. Its edges come from the live group and availability-zone relationships. |
| [Predictive risk](04-prediction.png) | Worker observations with simulated benchmark results. An unavailable horizon means there is no forecast for that sample. |
| [AI recommendations](05-advisory.png) | Archived Ollama interpretations of simulated and synthetic scenarios. No live model call or recovery instruction. |
| [Incident management](06-incidents.png) | Six synthetic and simulated lifecycle examples. The DynamoDB label identifies the configured history source. The example rows are local fixtures. |
| [Self-healing](07-self-healing.png) | Successful local rehearsal after an explicit simulation approval. The 38 seconds and request outcomes are modeled. |
| [Recovery and resilience](08-recovery.png) | Historical EKS baseline, local PostgreSQL drill with synthetic transactions, synthetic workflows and local simulation. The historical live label describes origin. |
| [Control-plane architecture](09-architecture.png) | Browser-rendered technical diagram of the observation, warning, recovery and operator paths. |
| [GitHub Actions results](10-actions.png) | Browser-rendered evidence sheet from the actual GitHub API responses and test log at bcbfe48. This is a summary of the runs, separate from the GitHub interface. |

## Capture and provenance

Playwright captured the dashboard at 2560 pixels wide. Capture-only labels explain provenance. Instance, deployment, scaling group and incident identifiers were masked in the browser before capture. No application files, measurements or outcomes were altered. The architecture and CI sheets are 2400 × 1500. The cover is 1672 × 941.

The [hosted validation](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/runs/51980435326) and [security run](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/runs/51980435310) both succeeded. The [regression job](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/actions/runs/51980435326/job/160715404186) recorded 235 tests in 11.725 seconds with an OK result. The workflow used a synthetic audit fixture. Protected archive verification ran separately.

For a five-image introduction, use the cover, operations overview, selected dependency graph, self-healing simulation and recovery history. Retain the source labels when sharing.
