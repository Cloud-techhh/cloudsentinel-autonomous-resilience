# CloudSentinel Architecture

![v1.0 control plane](showcase/09-architecture.png)

The v1.0 monitoring deployment routes advisory events separately from recovery. See the [release boundaries](releases/v1.0.0.md). The sections below describe the broader design, including future integrations. FIS, paid inference and live recovery are disabled.

## Reference design

CloudSentinel is a resilience-control plane that observes a test workload, executes approved fault experiments, measures recovery behavior, invokes only predefined recovery workflows, and records evidence for learning and scoring.

```mermaid
flowchart LR
    Workload[Workload]
    Hub[Resilience Hub]
    FIS[FIS]
    Telemetry[CloudWatch / Prometheus]
    EventBridge[EventBridge]
    StepFunctions[Step Functions]
    Runbooks[Approved DR Runbooks]
    Verify[Recovery Verification]
    Bedrock[Bedrock Analysis]
    DynamoDB[DynamoDB History]
    Score[Resilience Score]

    Workload --> Hub
    Hub --> FIS
    FIS --> Workload
    Workload --> Telemetry
    Telemetry --> EventBridge
    EventBridge --> StepFunctions
    StepFunctions --> Runbooks
    Runbooks --> Workload
    Runbooks --> Verify
    Verify --> Bedrock
    Verify --> DynamoDB
    Bedrock --> DynamoDB
    DynamoDB --> Score
```

## Failure Detection

CloudSentinel defines workload-level and platform-level SLOs before experiments begin. CloudWatch and Prometheus provide health signals, latency, error rate, saturation, and dependency availability. EventBridge normalizes events and triggers a Step Functions workflow only when an event satisfies experiment or incident policy.

Detection should include:

- Health-check and synthetic-user failures
- Pod, node, and availability-zone impact
- Database connectivity and replication health
- Recovery time and data-loss measurements
- Guardrail and stop-condition violations

## Chaos Experiments

AWS FIS initiates bounded, reviewed experiments against controlled targets. Every experiment must define:

- Target resources and blast radius
- Expected steady state
- Maximum duration
- Stop conditions
- Rollback behavior
- Required approvals
- Evidence and audit retention

Initial scenarios should prioritize reversible, low-risk failures before network or data-impact experiments.

## RTO/RPO Engine

The RTO/RPO engine records timestamps for failure detection, mitigation, recovery, and objective validation. RTO is measured from degradation detection or declared start time until recovery verification succeeds. RPO is measured from data-loss estimation or verified recovery point to the incident start time.

For RDS test workloads, RPO evidence must be based on observed replication, snapshot, or transaction-loss measurements rather than assumed service guarantees.

## DR Orchestration

Step Functions orchestrates the experiment lifecycle and invokes predefined Lambda actions or runbook workflows. Orchestration includes approval gates, guardrail checks, recovery verification, and abort handling. Step Functions should not interpret free-form AI output as executable commands.

## AI Decision Boundary

Amazon Bedrock may:

- Analyze metrics and incident timelines
- Summarize failure evidence
- Explain likely causes
- Recommend a named policy-approved runbook
- Produce test and remediation suggestions for human review

Bedrock may not:

- Invoke AWS APIs directly
- Select arbitrary infrastructure actions
- Modify policy or guardrails
- Execute recovery outside an approved Step Functions workflow
- Treat generated text as authorization

Only predefined runbooks that pass policy validation and required approvals may execute recovery.

## Policy Guardrails

The policy layer defines the permitted targets, actions, durations, maintenance windows, and stop conditions for every experiment and runbook. Guardrails should be machine-readable and evaluated before execution and during recovery.

Later phases may use Kyverno for Kubernetes workloads and an OPA-style policy engine for cross-service decisions. Existing control-plane capabilities must fail closed if required policy evidence is missing.

## Resilience Scoring

The resilience score combines objective compliance, recovery speed, detection speed, automation coverage, experiment quality, data-loss performance, and recurrence risk. The initial model should remain explainable and produce a transparent breakdown with evidence references.

Scores should not reward executing more failures; they should reward safe learning and demonstrated recovery improvement.

## Incident History and Learning

DynamoDB stores incident metadata, experiment results, timeline records, recovery actions, verification evidence, AI summaries, policy decisions, and corrective actions. Data should be immutable or append-only where practical and suitable for audit and trend analysis.

Repeated incidents feed a reviewed improvement backlog. Humans confirm whether Bedrock recommendations are valid before they affect runbooks or future experiments.

## Future Multi-Region DR

Multi-region design is deferred. Before implementation, the platform must define region ownership, cross-region connectivity, replication objectives, failover triggers, DNS or traffic management behavior, split-brain safeguards, regional account boundaries, and recovery verification.

## Production Control-Plane Boundaries

The production control plane separates policy decision, experiment orchestration, recovery execution, verification, evidence storage, and AI analysis.

- API admission validates identity, policy, blast radius, maintenance windows, and concurrency.
- Step Functions orchestrates only explicit allowlisted runbook states.
- Lambda verifier tasks use independent telemetry and cannot replace policy decisions.
- DynamoDB stores incidents, audit events, leases, idempotency keys, and evidence references.
- KMS signs approval and audit artifacts.
- AI receives sanitized incident evidence and can only recommend an approved runbook.
- Human approval is mandatory for medium/high-risk actions.
- Stop conditions and kill switches run independently of the workload and AI.

The local implementation uses SQLite, an append-only hash chain, FastAPI, and local policy evaluation as a parity baseline before AWS deployment.
