# Public-release security review · v1.0.0

**Decision:** keep repository visibility private pending the owner's publication decision. This review covers the sanitized Git repository and its reachable history. Cloud deployment authorization is separate.

## Scope and findings

- Gitleaks scanned the worktree and reachable commits. Two generic-key matches in the rotation fixture were compared with SHA-256 hashes of the public DER keys. Both matched. No signing key was found.
- Reviewed indexed paths and historical blobs for credentials, environment files, state, saved plans, private keys, databases, custody material, cloud resource identifiers and personal identifiers. Remaining examples use placeholder accounts, documentation networks, a private test address, the AWS trust-store hostname and a synthetic event ID.
- Reviewed all showcase images and checked PNG metadata for embedded text, EXIF and private evidence. The graphics retain aggregate metrics, region, zone labels, capture times, workflow references and public project branding. The repository includes de-identified operational examples and synthetic test data.
- The private operator workspace, remote systems outside this repository, inaccessible or deleted Git objects, GitHub settings, job artifacts and third-party copies are outside the history scan. A clean scan cannot prove the absence of all sensitive information.
- Before changing visibility, review the operator's disclosure preferences for cloud topology, region, usage, costs, commit attribution and historical Actions output. Retain read-only workflow permissions and keep original evidence outside checkout and pull-request jobs.

## Deployment risks remain open

AWS-0040 and AWS-0041 flag the retained public EKS endpoint and its single IPv4 operator address. The source defaults to private access. The live exception requires independent review. The public subnet default changes remain unapplied. The explicit-key scanner exception for AWS-0039 is restricted to the version-guarded resource and expires on 26 March 2027. See the [deployment record](deployment.md) and [CI controls](ci.md).

Do not use this snapshot as a deployment package. No live recovery, key activation, FIS, RDS restoration or paid inference is authorized by this release.
