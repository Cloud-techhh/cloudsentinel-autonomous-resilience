# CloudSentinel Local Development

## Run Without AWS

All local work runs without credentials or cloud APIs.

```bash
PYTHONPATH=. python -m unittest discover -s tests -v
PYTHONPATH=. python -m control_plane.simulation.cli pod-failure --mode rto-pass --recovery-seconds 38
PYTHONPATH=. python -m control_plane.simulation.cli policy-check restore-data-snapshot
PYTHONPATH=. python -m control_plane.simulation.cli policy-check restore-data-snapshot --human-approved
```

## Validate Infrastructure Files

```bash
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
```

`terraform validate` requires provider initialization but does not authenticate or create AWS resources.

## Validate the Workload

```bash
docker build --platform linux/amd64 -t cloudsentinel-test-workload:local app/test-workload
helm lint helm/cloudsentinel-test-workload
helm template cloudsentinel-test-workload helm/cloudsentinel-test-workload
```

## Validate JSON and YAML

Use Python JSON parsing and PyYAML locally. The CI workflow performs the same checks.

## AWS Return Sequence

1. Restore AWS authentication.
2. Review and approve the Terraform plan.
3. Apply infrastructure only after the plan is reviewed.
4. Push the workload image to ECR.
5. Deploy the Helm chart or Kubernetes manifests.
6. Run native pod self-healing validation.
7. Enable FIS only after stop conditions and human approval are tested.
8. Onboard the remaining Resilience Hub and AWS observability resources.
