# CloudSentinel AWS Execution Sequence

This sequence is for use only after AWS authentication is restored. It describes no executable cloud action.

## 1. Infrastructure Preparation

1. Authenticate to AWS and select `ap-south-1`.
2. Run `terraform init`, `terraform fmt -check`, `terraform validate`, and `terraform plan`.
3. Review plan for unexpected replacement or destroy operations.
4. Apply the dev environment only after human approval.

## 2. Kubernetes Configuration

1. Update kubeconfig for the CloudSentinel EKS cluster.
2. Verify node readiness and private worker placement.
3. Verify ECR repository image scanning and immutable tags.
4. Authenticate Docker to ECR.

## 3. Workload Build and Deployment

1. Build the FastAPI image for `linux/amd64`.
2. Tag it with the Git commit SHA.
3. Push the immutable image to ECR.
4. Update the Deployment image and apply the Deployment, Service, and PodDisruptionBudget.
5. Wait for two ready replicas.

## 4. Workload Verification

Use port-forward or an internal test pod to verify:

- `/health` returns HTTP 200
- `/ready` returns HTTP 200
- `/api/test` returns HTTP 200

## 5. First Manual Recovery Validation

1. Record T0 when deletion is initiated.
2. Maintain synthetic request checks against the ClusterIP Service.
3. Count failed requests.
4. Record T1 when Kubernetes marks the Deployment unavailable.
5. Record T3 when the replacement pod is Ready and final replica count is two.
6. Calculate RTO as `T3 - T0`.
7. Require zero request failures before declaring the test complete.

## 6. Future Chaos Workflow

Only after manual validation:

1. Human approval authorizes the one-pod scenario.
2. Policy validates scope and stop conditions.
3. EventBridge receives the lifecycle event.
4. Step Functions invokes only the Kubernetes pod-replacement runbook.
5. CloudWatch and Prometheus provide recovery telemetry.
6. The verifier checks Ready replicas and synthetic traffic.
7. Bedrock may summarize evidence but cannot execute recovery.
8. DynamoDB stores the incident record and resilience score.

## Safety Boundaries

- Never delete more than one pod initially.
- Abort if both replicas become unavailable.
- Abort on node or cluster-control-plane failure.
- Abort at 60 seconds.
- Do not execute FIS until the approved FIS action and stop alarms exist.
- Do not create RDS or Bedrock resources during the base phase.
- No multi-region failover is permitted in this phase.
