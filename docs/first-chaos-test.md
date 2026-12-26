# First Chaos Test: One Pod Termination

## Scenario

Terminate exactly one Ready pod from the two-replica `cloudsentinel-test-workload` Deployment.

## Preconditions

- EKS cluster and private nodes are healthy.
- Deployment has two Ready replicas.
- ClusterIP Service is healthy.
- Synthetic traffic is available.
- Human approval is recorded.
- No active broader incident exists.

## Objectives

- RTO target: 60 seconds
- RPO: 0 seconds
- Allowed blast radius: one pod
- Request failure limit: zero for final native-recovery validation

## Strict Stop Conditions

Abort immediately if:

- Ready replica count falls below one.
- Replacement pod is not Ready within 60 seconds.
- Node or cluster control plane becomes unhealthy.
- Synthetic request failure rate exceeds 1%.
- Any pod outside the target namespace or Deployment is affected.

## Measurements

- Failure start timestamp
- Replacement pod creation timestamp
- Replacement pod Ready timestamp
- Final Ready replica count
- Failed synthetic requests
- RTO in seconds
- RTO pass/fail against 60 seconds
- RPO: 0

## Execution Result Rule

The native or orchestrated recovery passes only if two replicas are Ready, synthetic requests recover, RTO is no more than 60 seconds, and no stop condition was breached.

## FIS Boundary

The supplied FIS JSON is currently a design skeleton. AWS FIS must receive a validated pod or custom-action implementation before execution. This project does not imply that `aws:eks:pod` is directly supported for arbitrary FIS action IDs.
