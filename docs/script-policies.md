# Script policies

`Policy` is the only executable policy model. It has a complete script,
configuration, capability grants, and either platform or constitution scope.
Triggering is described by subscriptions, not a third policy category. The runtime
contract is `policykit-script-v2`.

## A workflow

```python
def setup(ctx):
    ctx.on("slack.message", begin, where={"data.channel_id": "C_REPORTS"})

def begin(event, ctx):
    if not event.data.get("text", "").startswith("report:"):
        return
    run = ctx.runs.start("Report review")
    run.state.set("report", event.data["text"])
    run.on("slack.message", reply,
           where={"data.thread_id": event.data["message_id"]})
    run.schedule(3600, remind)
    ctx.store.increment("reports_received")

def reply(event, ctx):
    # More complex phase/role/eligibility checks belong here.
    ctx.run.state.set("last_reply", event.data["text"])
    if event.data["text"] == "resolved":
        ctx.run.state.set("outcome", "resolved")
        ctx.run.complete()

def remind(ctx):
    ctx.log("Report is still open")
```

Use actual connected channel IDs. `ctx.store` is policy-wide; `run.state` uses the
same API with a run owner. `ctx.config` is read-only, pinned configuration. State
values are JSON, and `.increment()` / `.setdefault()` are atomic. Namespace views
(`ctx.store.namespace("reports")`) stay inside the same owner's scope.

`ctx.on(type, handler, where={...})` registers a policy listener; `run.on(...)`
registers a run listener. A filter takes one operator per field -- a bare scalar
for type-strict equality, or `{"in": [...]}`, `{"not": value}` (also a list, for
none-of), `{"prefix": text}`, `{"contains": text}`, `{"exists": true|false}`.
Text comparison is case-sensitive, because routing should not silently fold
case; handlers normalise text anyway.

Equality conditions are indexed in `SubscriptionFilter` and pruned by the
database, so a channel with many listening policies does not load all of them
for every message. The other operators run in `events.matches()` afterwards, on
an already small set. That makes the index only ever conservative: it may leave
in a subscription `matches()` rejects, never remove one it would accept.

Deliberately unsupported: regular expressions (a pathological pattern would run
for every event with no capability check in front of it), numeric comparison,
cross-field tests, and anything reading state. The test for a new operator is
whether it can be decided from the event alone, in constant time, with no I/O.

Filters compare scalar values on
`actor_id`, `mode`, `platform_id`, and `data.<field>`. Slack interactions expose
`data.action_id`, `data.message_id`, and `data.value`. Filters need not express all
business logic. Repeated registration with identical owner/revision/conditions is
idempotent; two different runs are two distinct subscriptions.

Callbacks take saved arguments and `ctx` last. `run.schedule(...)` binds the run;
`ctx.schedule(...)` uses the current run if one exists. Completing/cancelling a run
removes its listeners and cancels its pending timers. Pausing preserves both.
There is no `await`-based suspended execution or implicit periodic check.

## Optional voting

`run.votes.open(channel, title, options, eligible_voters=None)` returns a vote with
an ID, `.on(handler)`, `.results()`, `.ballots()` and `.close()`. Vote handlers receive
`vote.changed` or `vote.closed` and the bound `ctx.run`. Fetch that run's poll with
`ctx.votes.get(event.data["vote_id"])`. Results are counts; thresholds, ties, winners,
and approvals are script decisions. Multiple votes can coexist in a run.

The [two-round election example](../policykit/coding_agent/examples/03-election.json)
contains a complete script and scenarios. Its primary and final polls use the same
Slack provider as deployment; simulation replaces only platform transport.

## Permissions and governance requests

Default capabilities allow own-policy/run state, subscriptions, scheduling, platform
reads/messages and voting. Other operations require an explicit `action:<codename>`
grant. The coding agent reports literal operation grants for review before install.
A new revision cannot enlarge its current policy's grants at runtime. No state
interface accepts another policy ID or offers a query over completed runs.

`ctx.request` exists only for an explicit governed action assigned to this policy.
Its `.approve()` / `.reject()` decide that action once. These decisions do not
complete a run. `ctx.approve()` / `.reject()` are compatibility spellings for this
same request operation, and raise for ordinary observations. To reject a report or
vote, store that domain outcome in state; to moderate a message, invoke an explicitly
granted platform operation.

Administrators can read/set authority assignments at
`GET/PUT /api/app/policies/<id>/authority` with `{"action_types": ["constitution.*"]}`
or specific qualified names such as `constitution.policykitadduserrole`. Competing
assignments are rejected instead of resolved by policy order.

## Publishing and migration

Saving a draft never runs code. Installation runs `setup(ctx)` inside a transaction,
allows registration/state initialization and reads, and rejects external effects.
An immutable `PolicyRevision` pins code/configuration/grants. The persisted
`handler_registry` is a compatibility summary; `EventSubscription` drives dispatch.

Migrations `0032`–`0034` preserve stored values and historical proposals. They rename
policy store rows to scoped `StateEntry`, archive old installation metadata in
`PolicyMigrationArchive`, map old trigger policies to platform scope, disable old
installs, and cancel old pending callbacks/proposals. Existing authoring and agent
records retain their IDs and relations. Back up before applying to a connected
installation; inspect old scripts and reinstall explicitly. No live Slack migration
is performed as part of code review/testing.

Tests use `manage.py test tests webapi coding_agent`; migration coverage creates a
separate PostgreSQL database. See [runtime-architecture.md](runtime-architecture.md)
for lifecycle, dependency boundaries and execution limits.

The proposal cleanup keeps historical table mappings in `policyengine/history/models.py`
with writes disabled. `Vote`/`Ballot` are optional feature records in
`policyengine/features/models.py`. Migration `0036` preserves original columns and
links while naming remaining archive references `legacy_*`; no old ballot data is
deleted. Current dashboard responses contain `runs` and `action_requests` only.
