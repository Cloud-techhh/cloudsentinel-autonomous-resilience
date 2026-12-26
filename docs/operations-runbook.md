# CloudSentinel Operations Runbook

## Local Startup

```bash
docker compose up --build -d
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:9090/-/ready
curl http://127.0.0.1:3000/api/health
```

## Local Shutdown

```bash
docker compose down
```

Preserve incident data before removing the named volume:

```bash
docker compose down
python scripts/backup_store.py --database data/cloudsentinel.db --destination backups/cloudsentinel.db
```

## API Authentication

Set `CLOUDSENTINEL_API_KEY` in the control-plane environment and send `X-API-Key`. The public health and metrics endpoints remain unauthenticated.

## Incident Response

1. Verify both replicas and synthetic traffic.
2. Stop the experiment if ready replicas fall below the policy minimum.
3. Record failure start and recovery timestamps.
4. Verify health with consecutive successful checks.
5. Measure RTO and RPO from independent evidence.
6. Store the incident and append audit events.
7. Generate mock or approved AI analysis only after recovery evidence exists.
8. Require human approval for medium/high-risk runbooks.

## Stop Conditions

- Ready replica count is below the policy minimum.
- The target duration reaches 60 seconds.
- Any target node or cluster control plane is unhealthy.
- Synthetic request failure rate exceeds policy.
- An experiment lease expires or ownership is lost.

## Backup and Restore

Back up the local SQLite database while the service is stopped or use a consistent snapshot tool in production. In AWS, replace SQLite with KMS-encrypted DynamoDB and S3 audit evidence retention.

## Rollback

Stop experiment execution, expire active leases, deny new recovery actions, preserve audit events, and verify the workload through independent health checks.
