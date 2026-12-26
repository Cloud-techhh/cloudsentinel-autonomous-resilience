# CloudSentinel Threat Model

## Protected Assets

- AWS infrastructure and identity boundaries
- Kubernetes workloads and secrets
- Experiment evidence and incident history
- Recovery runbooks and approval decisions
- AI recommendations and model provenance

## Primary Threats

- Unauthorized or ambiguous experiment execution
- Oversized chaos blast radius
- Stale or forged telemetry
- Prompt injection in logs or incident history
- AI-generated arbitrary recovery commands
- Replay of approval or experiment events
- Privilege escalation through cloud or Kubernetes identities
- Audit-log deletion or modification
- Split-brain behavior during regional failover

## Required Mitigations

- Explicit runbook allowlist and schema validation
- Separate read, execution, and approval identities
- Signed incident and approval records
- Idempotency keys and distributed experiment leases
- Immutable audit storage with independent retention
- FIS stop conditions evaluated outside the target workload
- Health verification from independent synthetic checks
- Human approval for medium and high-risk runbooks
- Strict AI output schema and executable-action allowlist
- Multi-region regional lock and quorum safeguards
