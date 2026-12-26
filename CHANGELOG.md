# Changelog

## v1.0.0 · 26 December 2026

First portfolio release of the CloudSentinel control plane. The release packages the implementation frozen at [bcbfe48](https://github.com/Cloud-techhh/cloudsentinel-autonomous-resilience/commit/bcbfe488855d0f626cd09dcc751f33cf253d589b). The release commit contains documentation and showcase artwork only.

### Included

- Five-minute AWS monitoring, health normalization, dependency mapping and DynamoDB state and incident history.
- A nine-view local operations dashboard, opt-in authorized telemetry reads and a simulated recovery exercise.
- Policy checks, approval expiry, deduplication, recovery verification, resilience scoring and offline audit validation.
- Advisory risk forecasts, archived local Ollama analysis and local PostgreSQL backup, replay and integrity checks.
- Hosted regression, Terraform, manifest, dependency and container checks. See the [verification record](docs/showcase/README.md).

### Release boundaries

- The operator deployment added one monitoring table and updated two existing resources. No foundation changes were applied.
- The Git checkout uses placeholder identities, selected fixtures and de-identified observations. Original audit records and private drill material stay outside the release.
- AWS-0040 and AWS-0041 remain unresolved for the retained operator endpoint. See [security review](docs/release-security.md).
