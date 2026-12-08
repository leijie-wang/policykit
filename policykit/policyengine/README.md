# `policyengine/` — what each file is

Two generations of code share this Django app. The new engine could not take the
names `models.py` or `views.py`, so it worked around them, and the result reads
as more files than there are ideas. This is the map.

## The engine

The part to read first, in roughly the order a request moves through it.

| file | what it does |
| --- | --- |
| `events.py` | Matching. Which subscriptions does an event satisfy, and the SQL index that rules out the rest cheaply. |
| `engine.py` | Delivery. An event arrives, candidates are found, each gets a claim row, then its handler runs. |
| `script_runtime.py` | Installing and executing policy code. `run_script` is the single doorway into a policy's own functions. |
| `runtime_context.py` | The `ctx` a policy script sees. Everything a policy can do is a method here, and nothing else is reachable. |
| `state.py` | Scoped JSON storage behind `ctx.store` and `run.state`. |
| `script_guards.py` | What the restricted compiler forbids. |
| `capabilities.py` | Reads a script's AST to list the permissions it asks for, so a human can review them before install. |
| `diagnostics.py` | Writing and reading the record of every entry into policy code. |
| `messages.py` | A small platform-neutral vocabulary for structured messages. |
| `operations.py` | Authority for `requested`-mode actions: which policy decides for which action type. |
| `tasks.py` | Celery tasks: firing due timers, trimming logs. |
| `features/` | Optional, capability-gated additions with their own tables. Voting is the only one. The engine never imports them. |

## Tables

| file | what it holds |
| --- | --- |
| `models.py` | The community's nouns: `Community`, `CommunityUser`, `CommunityRole`, the action hierarchy, `Policy`, `StateEntry`, `ScheduledCallback`, `CommunityDoc`. Its last lines re-import the other two so Django sees one app. |
| `runtime_models.py` | The execution nouns: `PolicyRevision`, `PolicyEvent`, `PolicyRun`, `EventSubscription`, `SubscriptionFilter`, `EventDelivery`, `PolicyDiagnostic`, `ActionRequest`, `ActionAuthority`. |
| `features/models.py` | `Vote` and `Ballot`. |

The split is by generation, not by principle, and the names say "runtime" where
they mean "execution". It is left alone deliberately: `0001_initial` references
`runtime_models.default_capabilities` as a field default, so renaming the module
edits a migration to buy a better word.

## Plumbing

| file | what it does |
| --- | --- |
| `apps.py` | Django app config; imports `handlers.py` so its signal receiver registers. |
| `integration_registry.py` | How an integration hands the engine its adapter, so the engine imports no platform code. |
| `metagov_app.py` | Four lines creating the Metagov app singleton. |
| `handlers.py` | Receives Metagov's platform-event signal and turns it into a webhook action. |
| `management/commands/` | `manage.py` commands: installing policies, reading diagnostics, exporting the manifest. |

## Inherited, still load-bearing

| file | what it does |
| --- | --- |
| `views.py` | Slack/platform OAuth, sign-in, and enabling an integration. Live and on the critical path. |
| `api_views.py` | `/api/dashboard`, `/api/members`, `/api/community_doc`, `/api/settings`, `/api/logs`. The React frontend calls these, alongside the newer `webapi/` app. Two live API surfaces. |
| `serializers.py` | DRF serializers for the above. |
| `utils.py` | Shared helpers with ten importers across the integrations. |
| `integration_data.py` | Static descriptions of each integration for the connect screen. |

## Not here any more

The retired staged engine's tables, its `Proposal`/`DataStore`/typed-ballot
models, the Pika authoring models, `ActionType`, `Policy.handler_registry`,
`PolicyMigrationArchive`, and the form-post dashboard endpoints under
`main/policyengine/`. If a doc or comment mentions one, the doc is stale.
