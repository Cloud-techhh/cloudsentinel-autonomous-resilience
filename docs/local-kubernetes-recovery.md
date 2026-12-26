# Local Kubernetes Pod Recovery Validation

## Environment

- Kind cluster: `cloudsentinel-local`
- Kubernetes node: `cloudsentinel-local-control-plane`
- Workload: `cloudsentinel-test-workload`
- Deployment replicas: 2
- Service: ClusterIP port 80
- Local registry: `localhost:5001`

## Test Procedure

1. Deploy the Helm chart into Kind.
2. Verify two Ready replicas.
3. Start a temporary service port-forward.
4. Record the failure-start timestamp.
5. Delete exactly one workload pod.
6. Poll `/ready` and count failed requests.
7. Record when a replacement pod appears and the Deployment reaches two Ready replicas.
8. Verify `/health`, `/ready`, and `/api/test`.

## Actual Local Result

- Failure started: `2026-12-20T15:10:44.814961+00:00`
- Replacement Ready: `2026-12-20T15:10:51.309358+00:00`
- Actual RTO: `6.494 seconds`
- RTO target: `60 seconds`
- RPO: `0 seconds`
- Synthetic request failures: `0`
- Attempted requests: `22`
- Final Ready replicas: `2`
- Result: `passed`

## Reproduce

```bash
kubectl port-forward service/cloudsentinel-test-workload 18001:80
python scripts/kubernetes_recovery_test.py \
  --namespace default \
  --target-rto 60 \
  --health-endpoint http://127.0.0.1:18001/ready
```
