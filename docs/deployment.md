# Monitoring release and deferred foundation

**Monitoring deployed independently on 26 December 2026. Foundation changes remain unapplied.** See the [completion report](completion.md) for evidence and the outstanding independent decisions.

## Consolidated plan · 26 December 2026

Two independently managed states produced **one creation, four in-place updates, zero deletions and zero replacements**. Plan binaries stay outside Git. Only the monitoring stack was subsequently released. The combined plan is historical. Never reuse its saved plans.

| Root | Planned changes | Incremental monthly cost |
| --- | --- | --- |
| Foundation | Update only map_public_ip_on_launch to false on both public subnets | No new billable resource |
| Monitoring | Create one history table and update the collector and inline policy | Approximately $0.28 |

The foundation refresh normalized an EKS access entry's tags from null to an empty map. No tag or access change is planned. The private subnets, NAT, routing, cluster and workers stay unchanged. Review launch templates and public load balancer dependencies before approving the two subnet changes. They affect future address assignment.

The EKS module defaults to private access. A precondition requires a verified private administrator and emergency path before it allows a private-only plan. The review plan explicitly set retain_operator_endpoint=true and used the existing single IPv4 /32 from the verified cluster. Verify that address independently before any release. Public reachability from it remains a real exposure requiring independent acceptance until migration. Never set private_path_verified to bypass a failed preflight. A private-only migration requires its own plan and approval.

## Difference between source and operator scans

Trivy evaluated the private-by-default source on GitHub. A separate offline scan supplied the actual protected review inputs via `--tf-vars`. It reported AWS-0040 for the retained public endpoint and AWS-0041 for its public /32. Both findings remain active. The second finding becomes observable when the address is supplied explicitly. No CIDR, plan or state file is included in Git. Recheck the effective operator inputs and require independent review of these exposures before deployment. Scanning only the change set can miss the unchanged endpoint.

## Monitoring release

| Address | Change | Purpose |
| --- | --- | --- |
| `aws_dynamodb_table.telemetry` | Create | On-demand `cloudsentinel-dev-monitor-incidents` with partition and sort keys, TTL and deletion protection |
| `aws_iam_role_policy.job["collect"]` | Update | Remove simulated claims-index access and scope incident reads and writes to the live partition |
| `aws_lambda_function.job["collect"]` | Update | Package the collector and configure its history table |

One addition, two in-place updates, no replacements or deletions. The final refresh matched the prior telemetry plan's configuration, variables, planned values and resource changes. Terraform formatting and validation passed. The collector archive matched both the reviewed checksum and its source files. See plan and checksums. The binary plan stays in the authorized Terraform workspace and can contain sensitive state.

## Scope and repeatability

The monitoring root has its own state and uses the existing event bus. The collector reads managed node group metadata from the AWS EKS service, Auto Scaling group descriptions and CloudWatch metrics. It needs no Kubernetes endpoint, kubeconfig, VPC dependency, subnet changes or foundation state. The retained operator endpoint findings govern the foundation release. Neither has been accepted or waived.

The full monitoring plan ran from the protected workspace without targeting. The operator compared it with both saved monitoring reviews, verified the package and Terraform source hashes, validated the live role and ran the security scan, release evidence check and tests. The saved plan changed only the three addresses above. No public endpoint, new network path, reader identity or recovery permissions were added. The existing receiver and five-minute schedule stayed in place.

For future reviews, use the existing stateful checkout with the authorized non-root identity in Mumbai. Run formatting, validation, source checks, package verification and a fresh full plan. Stop on unexpected changes. A clean source export has placeholder identifiers and lacks deployment state. Do not deploy it. Check drift from the monitoring root using `terraform plan -input=false -detailed-exitcode`. Expect exit code zero. If rollback is needed, preserve the table and its evidence and review a plan restoring the prior collector package, configuration and policy.

## Security and cost

The collector's new table access is limited to GetItem and PutItem with a required DynamoDB leading key of `telemetry/v1/000000000000/ap-south-1/cloudsentinel-dev/live`. Read the policy source directly because Terraform resolves the new table ARN during creation. Existing regional metric and Auto Scaling describes, named EKS node-group describe, log delivery, snapshot writes and advisory early-warning publication remain. No dashboard reader grant, assessment signing, recovery-history access, remediation endpoint, new schedule or Kubernetes mutation is added.

At two workers and 8,640 cycles per month, budget approximately **$0.28/month incremental** before credits and variable storage, logs, additional transitions, retries and reader queries. This assumes five small state writes per cycle, two extra CloudWatch calls and one second of incremental Lambda time. See telemetry assumptions and regional rates. Existing infrastructure charges are separate.
