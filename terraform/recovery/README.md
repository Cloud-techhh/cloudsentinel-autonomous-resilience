# Dev recovery deployment

This directory has standalone state. Use AWS_PROFILE=cloudsentinel-admin and
AWS_REGION=ap-south-1. Never include sibling stacks in the plan.

From this directory, stage dependencies in a fresh .build directory and rebuild
after any worker change. Lambda supplies boto3.

```sh
python3 -m pip install --target .build --only-binary=:all: --platform manylinux2014_x86_64 --python-version 3.12 --implementation cp --abi cp312 --no-compile -r requirements-linux.txt
python3 package.py
terraform init
terraform fmt -check
terraform validate
terraform plan
```

Review before apply. synthetic.json is an EventBridge envelope for TestEventPattern.
Do not publish during planning. For post-deployment testing use a new incidentId
per scenario, the custom bus from bus_name, and only the source, detail-type
and detail from the fixture. Reusing an ID within the seven-day deduplication
window returns duplicate. TTL deletion is asynchronous. History retention is
30 days, control retention one day. Execution decisions expire at the 120-second
worker deadline. The Standard workflow timeout is 180 seconds.

The control_url output accepts AWS SigV4 signed POST requests for execute-api.
Only the configured IAM operator is accepted. Supply the exact running execution
ARN, incidentId and decision (approved, denied or stop). Example payload

```json
{"incidentId":"synthetic-recovery-002","execution":"<running execution ARN>","decision":"stop"}
```

The operator identity comes from API Gateway. Keep direct Lambda invocation,
PassRole and DynamoDB control writes restricted to trusted administrators.
Do not grant event producers those permissions. Stop takes effect at the next
worker boundary. Health-failure and data-loss simulations await approval.
The API cannot trigger a real recovery. No FIS, cluster, database restoration
or AI actions are packaged. Four alarms use AWS service metrics with no
notification subscription. Inspect alarm state in CloudWatch. Lambda logs
expire after seven days. Standard execution history is available in Step Functions.

## Optional post-recovery advisor

Build the independent advisor archive with `python3 package_advisor.py` before
planning. The existing worker package remains unchanged. The Terraform workflow
replaces its placeholder Pass state after StoreResult. The Lambda receives only
the incident key and execution ARN, compares them with the original claim and
reads the persisted result. Its output is discarded by Step Functions. Failures
route to the existing Outcome state. No AI decision authorizes a runbook.

Inference defaults off. The initial plan writes deterministic fallback reports
without granting InvokeModel. Only consider enable_inference after verifying
account authorization and approving spend. The optional permission is restricted
to google.gemma-3-4b-it in Mumbai. No Marketplace permissions are requested.
Review pricing in advisor.py again before enabling. By default, enabling inference selects one Bedrock Converse attempt with up to 600 generated tokens for passed or failed simulations. Costs are estimates. Unknown usage stays null.

The claims table retains seven days. The sparse prior-results index groups
completed incidents by workload, simulation provider and signal. The advisor
queries up to eight earlier results and cites at most three unexpired matches.
Existing rows without correlationKey and failureAt require backfill to participate.
No Scan permission is required by this version. Build both archives before planning. Only numeric metrics, fixed labels and flags enter
the model payload. Raw logs and IDs are excluded. Treat all generated prose
as untrusted, even with validation. Inspect references against original records.
A conditional claim prevents duplicate inference. If the advisor crashes after
claiming, the report may remain started until manually reconciled. Report TTL
is 30 days. Logs contain status and usage only.

## Provider selection

Keep ENABLE_INFERENCE off until explicitly authorized. Only trusted process
configuration selects providers. AI_PROVIDERS is a comma-separated order
(default bedrock). For a local-only process set AI_PROVIDERS=ollama and
OLLAMA_MODEL to a locally installed model; loopback is local to that process.
Do not configure remote fallbacks for local-only data. Use OLLAMA_NO_CLOUD=1
on the local server. No model is downloaded by the adapter.

Gemini requires GEMINI_MODEL and a runtime-injected GEMINI_API_KEY. Never
place keys in Terraform, source files or events. Set GEMINI_USD_PER_MILLION
to the selected model's input,output USD rates. Missing prices or unreported
usage produce a null total. Ollama estimates only API fees, excluding compute.
Each provider accepts uppercase-prefixed TIMEOUT (seconds), RETRIES (0–2),
MAX_TOKENS (output per attempt) and INPUT_BYTES (serialized prompt byte cap),
for example BEDROCK_MAX_TOKENS. Retries apply only to transient failures.
Each explicit fallback receives the same sanitized evidence and independent limits.
References are checked for membership, not semantic truth. Human review is required.
