# CloudSentinel Metrics

## Required Metrics

| Metric | Type | Purpose |
|---|---|---|
| `cloudsentinel_availability_percent` | Gauge | Synthetic availability percentage |
| `cloudsentinel_actual_rto_seconds` | Gauge | Most recent measured RTO |
| `cloudsentinel_target_rto_seconds` | Gauge | Policy RTO target |
| `cloudsentinel_failed_requests_total` | Counter | Synthetic request failures |
| `kube_pod_container_status_restarts_total` | Kubernetes metric | Pod restart count |
| `kube_deployment_status_replicas_ready` | Kubernetes metric | Ready replica count |
| `cloudsentinel_experiment_status` | Gauge | planned/running/recovering/passed/failed |
| `cloudsentinel_resilience_score` | Gauge | Current calculated resilience score |

## AWS Mapping Notes

Later, CloudWatch metrics and alarms may feed Prometheus remote-write or an exporter. DynamoDB incident history should remain the durable result record; Grafana should read the local Prometheus-compatible metric contract rather than implement AWS API calls directly.
