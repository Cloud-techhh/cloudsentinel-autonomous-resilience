# CloudSentinel Resilience Hub Test Plan

## Scope

The test plan covers the `cloudsentinel-test-workload` in a development EKS environment. It is documentation and configuration only until AWS access and infrastructure exist.

## Test Sequence

1. Verify infrastructure and test workload readiness.
2. Validate two Ready replicas and a healthy ClusterIP Service.
3. Establish synthetic traffic and baseline availability.
4. Run the one-pod termination scenario manually or through approved FIS later.
5. Record failure start, recovery detection, Ready replacement, RTO, RPO, and failed requests.
6. Verify the final replica count and synthetic health endpoints.
7. Store the incident result and trigger local or future AI analysis.

## Exit Criteria

- Both replicas are Ready.
- `/health` and `/ready` return HTTP 200.
- RTO is no more than 60 seconds.
- RPO is zero.
- Zero requests fail during recovery for the base native-recovery test.
- No stop condition was triggered.

## AWS Mapping

After AWS access returns, this plan maps to:

- FIS for bounded experiment execution
- EventBridge for lifecycle events
- Step Functions for orchestration
- CloudWatch and Prometheus for telemetry
- DynamoDB for incident history
- Bedrock for advisory analysis only
