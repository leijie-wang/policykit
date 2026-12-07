# Runtime architecture

PolicyKit runs complete event-driven Python scripts. A script owns the governance
procedure; the engine owns delivery, state boundaries, and execution lifecycle.

```mermaid
flowchart LR
  UI[Kevin's authoring interface] --> Agent[Django coding agent]
  Agent --> Test[Same engine with fake platform transport]
  Test --> Review[Review code, scenarios, configuration and permissions]
  Review --> Revision[Installed policy revision]
  Platform[Platform API] <--> Gateway[Local Metagov gateway]
  Gateway --> Integration[PolicyKit integration and feature providers]
  Integration --> Event[Canonical event]
  Event --> Subscription[Policy and run subscriptions]
  Subscription --> Handler[Script handler]
  Revision --> Handler
  Handler --> State[Scoped policy or run state]
  Handler --> Integration
```

| Part | Responsibility | Code |
| --- | --- | --- |
| Policy / revision | Name, platform or constitution scope, immutable installed code/configuration/grants | `policyengine/models.py`, `runtime_models.py` |
| Run | Explicit workflow instance; active, paused, completed, cancelled, error | `runtime_context.py` |
| Subscription | Persisted function name, revision, optional run, preliminary `where` filter | `events.py` |
| Delivery | One event/subscription occurrence, completion/error; no automatic new run | `engine.py` |
| Storage | Same key/value API for policy and run owners; read/write grants and atomic increments | `state.py` |
| Request | An action awaiting an explicit authority's decision; separate from run lifecycle | `operations.py` |
| Feature | Optional shared contracts and storage, such as votes and ballots | `features/models.py`, `features/voting.py` |
| Integration | Platform normalization, API adapter, concrete features | `integrations/slack/` |
| Gateway | Authentication, API transport, verified incoming events | `vendor/metagov/` |

The engine never infers that a thread belongs to a particular workflow. Scripts
start a run and register its listeners. Filters reduce candidate handlers; complex
conditions remain Python. The same event can validly reach multiple runs.

Votes are independent feature instances, not the run itself. A run can have zero,
one, or many votes. PolicyKit owns ballot state and voting behavior. Slack's UI
and interaction parsing live in its integration. Feature events are private to the
owning policy; internal vote buttons are not rebroadcast as public script events. Other integrations can implement
the shared contract or offer their own features; a universal voting interface is
not imposed on every platform.

Policy state is intentionally curated by the script. There is no past-run search
API. `ctx.get_run(run_id=)` only reopens an owned unfinished run. Policy details expose
code/configuration/grants, not private stored state. Raw ORM objects, clients and
credentials are absent from script context. Trusted backend extensions can add
reviewed Django models; scripts cannot change the schema.

## Choices worth reviewing

- **One authority per action type.** Community administrators explicitly assign
  qualified operation names (or `platform.*` / `constitution.*`) to an installed
  policy with `governance.decide`. Unassigned requests stay pending with an error.
  Observers cannot approve, reject, or implicitly delete platform content.
- **Publishing ends everything in flight.** Installing a revision cancels this
  policy's active runs, closes their open votes, and retires every listener and
  pending timer it had, run-scoped ones included. Letting live runs finish on
  the code they started with is defensible, but it leaves two versions of one
  policy answering the same channel, and a reader cannot tell which one
  answered them. Current grants can still revoke permissions from an old run.
- **Conservative migration.** Old proposals remain historical. Existing installs
  become inactive drafts and pending callbacks are cancelled; migrations never
  rerun setup, infer run boundaries, or execute platform actions.
- **Serialized policy state.** A database row lock serializes handlers for one
  policy and protects shared updates. Independent policies can run separately.
  This favors understandable behavior at community scale over maximum throughput.

## Current limits

The live handler executes synchronously under RestrictedPython; it is a language
restriction, not a separate-process security boundary or CPU limit. Rehearsal does
run in a disposable subprocess/database with networking disabled. A slow live
handler can delay a webhook response. Deliveries/timers are claimed once; failed
or interrupted effects are not blindly retried. External API effects and database
transactions are not one atomic transaction. There is no arbitrary suspended
Python-stack recovery or claim of exactly-once external effects.

Slack is the implemented script adapter and voting provider. The current helper
offers single-choice ballots rendered as Slack buttons, with one replaceable ballot
per voter. Ranked and emoji-reaction polls are not automatically translated.
The old proposal, datastore and ballot tables are mapped only in
`policyengine/history/models.py`, without executable helpers and with writes
disabled. Current voting records live in `features/models.py`. Legacy integration
vote receivers and polling have been removed; upstream Metagov process classes
remain for other gateway consumers. The dashboard/API expose runs and action
requests rather than the retired proposal lists.

See [script-policies.md](script-policies.md) for the API/example and migration
instructions, and [coding-agent.md](coding-agent.md) for authoring/testing.

## Verification for this restructuring (2026-11-19)

- 129 backend tests passed, including state isolation, concurrent increments,
  revision pinning, routing, multiple polls, request authority and migrations.
- 20 browser tests passed; the three flows using the real backend also passed
  after its final refresh. The frontend production build passed.
- A separate Docker stack started from a fresh database. All three supplied
  examples completed through the coding-agent worker, including the two-round
  election; a deliberately broken script produced a persisted failure report.
  Routes, sessions, CSRF, static assets and Django system checks passed.
- The container imports `/app/vendor/metagov/metagov/__init__.py`. Neither tests
  nor the demo used live platform/model credentials. The connected Slack database
  was not migrated; review and explicit reinstallation are still required there.

## Active checkout and historical data (2026-11-20)

`repos/policykit` now checks out `refactor/script-policy-only`. **Since
2026-12-06 the Slack-connected stack runs from this folder too.** The hidden
linked worktree is a detached snapshot kept for reference only; nothing runs
from it. Develop, review and deploy in the main folder.

Migration `0036_mark_historical_links` and the accompanying logger/webapi migrations
rename Python attributes to `legacy_*` while preserving the original database
columns and relationships. Old proposals, all four ballot types and stored values
remain available for archive inspection. The runtime no longer imports those
models or offers their execution helpers. Historical names remain in old migrations.

Validation: all 131 backend tests passed, including migration fixtures preserving
old proposals, all four ballot types, stored values and historical links. All 20
browser checks passed after correcting one test fixture reference. The frontend
build, migration consistency check and isolated Docker smoke flows also passed.
The refreshed review demo is available at `http://localhost:5176`; the existing
Slack-connected processes and database remain on the preserved snapshot.
