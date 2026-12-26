# CloudSentinel Test Workload

## Topology

The test workload is a stateless FastAPI deployment with two replicas in Amazon EKS. A Kubernetes ClusterIP Service provides internal load balancing across the replicas. Workers run in private subnets across two availability zones.

```mermaid
flowchart LR
    Client[Internal Test Client] --> Service[ClusterIP Service]
    Service --> PodA[FastAPI Pod A]
    Service --> PodB[FastAPI Pod B]
    PodA -->|Stateless| Service
```

The workload exposes:

- `GET /health` for liveness
- `GET /ready` for readiness
- `GET /api/test` for synthetic validation and pod identity

## Failure Scenario: Terminate One Backend Pod

### Objective

- **Failure:** Delete or terminate one of the two backend pods.
- **Expected recovery:** Kubernetes recreates the pod and the Deployment returns to two ready replicas.
- **RTO target:** 60 seconds.
- **RPO:** 0 seconds, because the test workload holds no persistent state.

### Stop Conditions

Stop or abort the scenario if:

- Both replicas become unavailable.
- The replacement pod does not become ready within the 60-second objective.
- The cluster reports a broader node or control-plane failure.
- Synthetic traffic records sustained errors beyond the approved test threshold.

## RTO Measurement Method

Record high-resolution timestamps from the same monitoring source where possible:

1. `T0`: Pod deletion or termination start is observed.
2. `T1`: The deployment reports one or more unavailable replicas.
3. `T2`: Kubernetes creates the replacement pod.
4. `T3`: The replacement pod passes readiness and the Service restores two healthy endpoints.

The measured RTO is:

```text
RTO = T3 - T0
```

The recovery is successful only when both replicas are ready and continuous synthetic traffic succeeds for a verification window. RPO remains zero because no application data is written or retained.

## Kubernetes Behavior

The Deployment uses rolling and replacement behavior from Kubernetes while retaining a second replica. Readiness prevents traffic from reaching an unavailable pod. A liveness probe detects an unhealthy process, and the pre-stop delay plus termination grace period allow graceful shutdown.

This scenario is manual and manual-approval based until FIS execution is implemented.
