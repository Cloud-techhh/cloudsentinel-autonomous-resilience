# CloudSentinel Production Maturity Roadmap

## Production Control-Plane Requirements

A production deployment must provide strong isolation, auditability, least privilege, bounded execution, verified telemetry, and human governance.

## Phase 1: Local Control Plane

- FastAPI control-plane API
- SQLite incident repository for local parity
- Append-only audit events
- Experiment leases and deduplication
- Policy allowlists and human approval gates
- RTO/RPO scoring and deterministic incident results
- Mock AI analysis with strict JSON schema

## Phase 2: AWS Foundation

- Remote Terraform state with encryption and locking
- Multi-AZ VPC with private workloads and controlled egress
- EKS with managed identities and IRSA
- Private ECR and image signing
- Central CloudWatch Logs and metrics
- DynamoDB incident and audit stores
- KMS-managed encryption keys
- GitHub OIDC CI with environment approvals

## Phase 3: Resilience Control Plane

- EventBridge experiment lifecycle events
- Step Functions state machines with isolated task IAM
- Lambda verifiers and bounded Kubernetes actions
- FIS templates with stop conditions and rollback gates
- SNS escalation and paging integration
- Prometheus and Grafana dashboards
- DynamoDB leases and idempotency keys

## Phase 4: Production Safety

- Environment and service risk tiers
- Human approval with immutable evidence
- Policy-as-code validation in CI and runtime
- Signed experiment and incident manifests
- Rate limits, concurrency limits, and maintenance windows
- Kill switches and automatic abort paths
- Chaos budget and blast-radius budgets
- Regional failure-domain constraints

## Phase 5: AI and Learning

- Retrieval from verified incident history only
- Prompt provenance and model/version tracking
- Structured output validation and confidence bounds
- Human feedback and recommendation disposition
- Drift and hallucination monitoring
- AI recommendations never gain direct execution authority

## Phase 6: Multi-Region DR

- Regional active/active or warm standby strategies
- Independent control-plane regions
- Cross-region replication evidence
- DNS and traffic failover controls
- Split-brain detection and quorum safeguards
- Multi-region RTO/RPO verification
