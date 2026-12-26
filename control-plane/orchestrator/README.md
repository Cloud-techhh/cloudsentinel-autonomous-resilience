# Local incident recovery

Run from the repository root in a virtual environment with dependencies from
`control-plane/orchestrator/requirements-test.txt`.

```
python -m unittest tests.test_recovery_flow tests.test_orchestration_guardrails tests.test_fis tests.test_control_plane tests.test_local_recovery_result
```

The disabled CloudFormation rule fragment expects RecoveryStateMachineArn and
EventBridgeTargetRoleArn. Substitute RecoveryWorkerArn into workflow.asl.json.
The worker entry point is control_plane.orchestrator.recovery.handler.
Package the schema with the worker. The target receives the entire EventBridge
envelope. Times are epoch seconds. A detector must supply observed failure and
detection times. No polling of live infrastructure is configured.

The local test table uses reserved sort keys for claim, approval, stop and result.
The native stack separates controls, claims/results and timestamped history.
See ../../terraform/recovery/README.md for the IAM-authenticated control API.
A separate trusted operator must write approval records with execution (Step
Functions execution ARN), runbook, approver, decision (approved or denied)
and expires (epoch seconds). A stop record halts processing at the next worker
boundary. No operation cancels external work mid-flight. Restrict control
writes separately before deployment. Claims suppress redelivery, including
after a crashed execution. Reconcile stranded claims manually.

The handler enables only simulated recovery. FisEvidence consumes completed
runner logs through an injected loader. It never starts FIS. Stateless RPO is N/A. The score normalizes RTO and availability over 70 points. Data loss and restart scenarios
are synthetic. Baseline detection latency is unavailable. Local tests use a
subset of ASL and Moto DynamoDB, not the AWS Step Functions runtime.
