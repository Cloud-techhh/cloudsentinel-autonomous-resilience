# CloudSentinel Local Control-Plane API

The local API provides a production-shaped interface for experiments without AWS dependencies.

## Endpoints

- `GET /health` — Service health
- `GET /v1/experiments` — List incidents
- `POST /v1/experiments` — Create an approved experiment
- `GET /v1/experiments/{experiment_id}` — Read incident state
- `POST /v1/experiments/{experiment_id}/result` — Store a verified result and mock postmortem
- `GET /v1/experiments/{experiment_id}/audit` — Verify and return hash-chained audit events

## Safety Rules

- Unknown runbooks are rejected.
- Medium/high-risk actions require human approval.
- Experiment records are persisted locally in SQLite.
- Audit events are append-only and hash-chained.
- The API never invokes AWS, FIS, Bedrock, or recovery infrastructure.

## AWS Parity Mapping

- SQLite becomes DynamoDB.
- FastAPI becomes containerized EKS or Lambda/API Gateway workloads.
- Hash-chain audit becomes DynamoDB plus KMS signing or independent audit storage.
- Local lease rows become DynamoDB conditional writes.
- In-memory policy becomes versioned policy-as-code stored and signed.
