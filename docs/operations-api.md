# Local operations API

Start the single-worker server from the [quickstart](../README.md). The base URL is `http://127.0.0.1:8765`. Inspect [OpenAPI](http://127.0.0.1:8765/openapi.json) while it runs. This process has no recovery provider or cloud write endpoint. The experiment service on port 8080 is separate.

| GET path | Result |
| --- | --- |
| `/api/dashboard` | Combined snapshot including telemetry, historySource, incidents, demo and the archive views below |
| `/api/telemetry` | Readings, graph and risk when present, sourceMode, stale and liveReadFailed |
| `/api/incidents` | Newest transitions first. Optional evidenceType is live, synthetic or simulated |
| `/api/history?view=event` | Live partition only. Use view=state for current series. Pass nextCursor as URL-encoded cursor to continue |
| `/api/discovery`, `/api/benchmark` | Archived topology and synthetic evaluation |
| `/api/recommendations` | Historical Ollama advice and action names. No model calls |
| `/api/recovery`, `/api/dr` | Recovery observations and verified local PostgreSQL evidence |
| `/api/audit`, `/api/costs` | Selected historical actions and estimates with periods and provenance |
| `/api/demo` | Current rehearsal and DR evidence status |

Times are UTC Unix seconds, durations in seconds and availability in percent. Missing values stay unavailable. Event identity includes evidence class, environment, source, resource, metric and opening time. The [journal schema](../contracts/telemetry-v1.schema.json) defines the DynamoDB page. Each Query evaluates up to 50 items, then drops expired entries. Follow the cursor even for an empty page. Invalid query values return 422. Disabled or unavailable history returns 503.

## Read boundaries

Both optional switches default to off. Set them in the server environment before startup. The browser cannot specify a profile, account, resource, table or region.

- `CLOUDSENTINEL_LIVE_READS=1` enables the existing one-shot collector on demand. It verifies the configured admin user ARN in ap-south-1, reads node group membership, capacity and metrics, and probes the configured local Prometheus source. The dashboard caches attempts for five minutes. A failed read marks the fallback stale. Inspect retrievedAt and sampledAt before interpreting a measurement.
- `CLOUDSENTINEL_HISTORY_READS=1` requires the deployed monitoring history table in the protected environment and an already authorized profile. It queries the live partition through the existing Journal. The dashboard caches the first event page for five minutes. Direct history requests issue a fresh Query. No reader grant is provisioned here.
- Both use the existing cloudsentinel-admin profile. The code confines calls to reads. This profile has broader authority than the dashboard needs. A hosted service would require its own scoped identity, authenticated users and transport security.
- Without remote history, new live observations feed a process-local preview capped at 50 transitions. Duplicate and older observations are ignored. Missing data cannot resolve incidents. Preview resets at restart. Saved telemetry cannot generate new live incidents. Fixture events remain labeled independently in each mode.

## Simulation contract

POST requests require JSON and the header `X-CloudSentinel: dashboard`. Start with an empty object. For approve, deny or stop supply only the current incidentId. A decision applies once within 120 seconds. Conflicts return 409, unexpected fields return 422 and missing headers or cross-origin requests return 403.

```sh
curl -fsS http://127.0.0.1:8765/api/demo/start \
  -H 'Content-Type: application/json' -H 'X-CloudSentinel: dashboard' -d '{}'
```

Submit the returned ID to `/api/demo/approve`, `/api/demo/deny` or `/api/demo/stop` as `{"incidentId":"<returned ID>"}`. Stop is available while the decision is pending. The process shares one rehearsal with all local clients. Origin and Host checks, a restrictive content policy and no-store responses reduce browser exposure. Any local process can supply the header. Keep the server private and never interpret a simulation decision as authenticated AWS approval. Preserve the independent signing and freshness gates.
