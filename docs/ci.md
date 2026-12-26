# Validation and release gates

Both GitHub Actions workflows use read-only repository access and omit cloud credentials, registry pushes and deployment steps. Configure branch protection to require both workflows. Hosted runs cannot verify the private audit records. Release remains blocked pending protected validation and security review. See the [completion report](completion.md). The local evidence below covers individual checks.

## Reproduce

Use the [Python environment](../README.md) and Docker with the local engine running. The consolidated suite uses temporary TLS credentials and a PostgreSQL 16 container on a random loopback port. The script stops its container and removes the fixture on exit.

```sh
export AWS_DEFAULT_REGION=ap-south-1 AWS_EC2_METADATA_DISABLED=true
P="$(command -v python)" sh scripts/test_dr_execution.sh --all
python -m scripts.ci_checks
docker compose config --quiet
make helm
kubectl kustomize app/heal-observer >/dev/null
node --check dashboard/dashboard.js
```

For browser validation use a fresh offline dashboard on port 8765. The check starts and approves a simulated rehearsal for each viewport. It writes local screenshots under reports/final/browser.

```sh
python -m pip install playwright
python -m playwright install chromium
python scripts/check_dashboard.py
```

The [local pipeline](../.github/workflows/local-validation.yml) also builds the collector in an ephemeral checkout, exercises Moto persistence, checks JSON and YAML and validates seven Terraform roots. Run `bash scripts/ci_terraform.sh` only on Linux x86_64 with Python 3.12 and Terraform. It stages a validation-only receiver placeholder in an isolated copy. Never deploy those artifacts. Keep the original receiver checksum for release.

## Evidence and disposition

- Consolidated suite, collector ZIP, browser, Terraform and Helm passed.
- Resilience gates check baseline recovery, offline audit fixtures, inactive DR window and fixed prediction scenarios. Passing the regression comparison permits no new prediction authority.
- The [security pipeline](../.github/workflows/security-validation.yml) checks four Python dependency sets, non-root image execution, fixable high and critical vulnerabilities and infrastructure misconfigurations. Local rebuilds of control plane and workload cleared the initial eight findings per image after updating the web stack and removing runtime pip. CI builds linux/amd64 separately.
- The local workload and Helm templates now specify non-root execution, no service account token, dropped capabilities, runtime-default seccomp and a read-only filesystem. No cluster mutation occurred.
- AWS-0164 is corrected on both subnet definitions. AWS-0040 remains enabled in Trivy. The secure default closes public access, with migration guarded by plan-time tests. The operator plan retains one restricted address and requires separate security review.
- AWS-0039 checks for an explicit customer-managed key. [EKS default encryption](https://docs.aws.amazon.com/eks/latest/userguide/envelope-encryption.html) covers API data from Kubernetes 1.28. A single resource-level false-positive annotation expires 26 March 2027. Terraform rejects older versions. A mocked negative test enforces this condition. This exception does not establish compliance with a customer-managed key requirement.

## Evidence separation

Hosted tests verify a five-record synthetic export using pinned file and chain digests plus P-256 signatures. Only the public key is retained. Tests redirect trust pins within their local scope and separately assert that production rejects the fixture. Synthetic data never replaces the historical archive. Before release, run `python -m scripts.ci_checks --private-custody` in the protected checkout. It requires exact equality of the two historical archives and validates their original pinned digests and chain. A deleted legacy HMAC key prevents historical reauthentication. Never upload these files to CI.
