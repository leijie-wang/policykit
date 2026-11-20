# Script generator contract

The generator, simulation and deployment use `policykit-script-v2`. The checked-in
[`generated_policy_manifest.json`](../policykit/policyengine/generated_policy_manifest.json)
describes context, runs, storage, requests, votes, events and platform operations.
Regenerate it with `python manage.py export_script_manifest`; a test detects drift.

The authenticated workflow is:

1. `POST /api/app/agent/runs` with `mode`, `policy_text`, `policy_name`, optional
   `configuration`, and either a supplied `script`/`scenarios` or generation mode.
2. `GET /api/app/agent/runs/<uuid>` to inspect generated code, requested capabilities,
   the tested configuration, and scenario results.
3. `POST /api/app/agent/runs/<uuid>/install` with `{"confirm": true}`. Installation
   verifies community, creator permissions, passing tests, code hash, configuration
   and current runtime fingerprint. This is the explicit publication step.

The old shared-secret `POST /api/generated_policies/deploy` returns **410**. It must
not provide a second route around tested-artifact installation. Its existing context
endpoint remains read-only for older clients; the current UI uses authenticated
community context.

Scenario fixtures and supported assertions are documented in
[`coding_agent/contract.py`](../policykit/coding_agent/contract.py). Both successful
execution and domain state can be asserted separately: `run_status`,
`run_state_equals`, `run_count`, `store_equals`, `vote_results`, message counts, and
platform action counts. `proposal_status` is retired. `vote_cast` is a simulation
fixture that clicks the actual integration provider's poll; scripts subscribe to
`vote.changed`, not to a fictitious platform API.

The fingerprint includes runtime, feature, integration, simulation and local
gateway source. The simulator starts a fresh database for each process and rolls
back each scenario. It exposes neither provider credentials nor live networking.
