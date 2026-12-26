# Local to AWS Observability Mapping

## CloudWatch

- EKS workload and application logs can feed CloudWatch Logs.
- Native CloudWatch metrics can feed alarms and EventBridge rules.
- FIS lifecycle events can be normalized into experiment events.

## Prometheus/Grafana

- Prometheus scrapes Kubernetes and workload metrics locally or in EKS.
- Grafana consumes the metric names defined in `metrics.md` and renders `grafana-dashboard.json`.
- AWS managed Prometheus or remote-write may be chosen later, but is not configured in this phase.

## EventBridge and Step Functions

- EventBridge receives stop conditions and experiment lifecycle signals.
- Step Functions orchestrates approved recovery and verification.
- DynamoDB stores the durable incident-history source for recent-incidents panels.

## Mapping Rules

- `cloudsentinel_actual_rto_seconds` must come from experiment timestamps, not estimated deployment duration.
- `cloudsentinel_failed_requests_total` must be the synthetic client count.
- Replica and restart panels use Kubernetes metrics.
- Dashboard pass/fail values must come from policy evaluation and incident records.
