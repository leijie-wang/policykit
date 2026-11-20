# Kevin's authoring backend adapter

The original authoring UI is retained under `frontend/public/policy-authoring/`.
`prompts.py` preserves Kevin's chat, flow, field-resolution, and policy-object
prompts from [policy-llm](https://github.com/kevvnbk/policy-llm), commit `cca07ca`.
`export.py` contains his pure policy-object validation/rendering helpers. FastAPI,
unscoped disk logs, the external pipeline proxy, and shared-secret deployment
are not imported.

All endpoints require an authenticated PolicyKit session. POSTs also require
CSRF and community administrator access:

| Endpoint under `/api/app/agent/authoring/` | Purpose |
| --- | --- |
| `context` (GET) | Signed-in community and configured capabilities |
| `chat` | `{state, message}` → reply, choices, comparisons, visualization, form |
| `flow` | `{state}` → validated flow projection with lanes, dials and messages |
| `resolve-field` | `{state, block_id, field_name, input_text}` → resolved field |
| `generate` | `{state, policy_name}` → validated policy specification and text |

The existing `/api/app/agent/runs` endpoint queues a single requested generation
and test run. Opening a policy and saving a draft never start one. The original
UI falls back to a local diagram and free-text field values when model calls are
unavailable. Conversation, original UI review state, and test annotations are
stored with the policy via `webapi.PolicyAuthoringState`.

Live configuration stays on the backend:

```dotenv
POLICYKIT_AGENT_LIVE_ENABLED=1
POLICYKIT_AUTHORING_MODEL=us.anthropic.claude-opus-4-6-v1
POLICYKIT_AGENT_MODEL=us.anthropic.claude-opus-4-6-v1
AWS_REGION=us-east-1
AWS_BEARER_TOKEN_BEDROCK=your-bedrock-api-key
```

The example model is Kevin's configured model; account access still depends on
the key. IAM environment credentials or an explicitly configured AWS profile are
also supported. No provider credentials are accepted by browser endpoints.

For the native local stack, put these settings in ignored `.local/authoring.env`
and run `python3 scripts/dev.py restart-authoring`. That command refuses to
interrupt queued/running coding jobs. A supplied API key takes precedence over
SSO; the user can instead refresh a configured profile with `aws sso login`.
For Compose, supply the same values through backend environment configuration.
No provider credentials are passed to the frontend service.

Tests mock the provider. No paid chat or generation call is required for the
automated suite. The coding agent generates and tests the actual PolicyKit script
format. A passing run exposes explicit installation through the scoped run API;
see [the connected workflow](coding-agent.md). Saving a draft never installs it.
