# Script policies

`Policy` is the only executable policy model. It has a complete script,
configuration, capability grants, and either platform or constitution scope.
Triggering is described by subscriptions, not a third policy category. The runtime
contract is `policykit-script-v2`.

## A workflow

```python
def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=begin,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "report:"},
            "author": "member",
        },
    )


def begin(event, ctx):
    run = ctx.start_run(label="Report review")
    run.state.set(key="report", value=event.data["text"])
    run.on(
        event_type="slack.message",
        handler=reply,
        where={"data.thread_id": event.data["message_id"]},
    )
    run.schedule(delay_seconds=3600, handler=remind)
    ctx.store.increment(key="reports_received")


def reply(event, ctx):
    # Role, phase and eligibility checks belong here, not in the filter.
    ctx.run.state.set(key="last_reply", value=event.data["text"])
    if event.data["text"].strip().lower() == "resolved":
        ctx.run.state.set(key="outcome", value="resolved")
        ctx.run.complete()


def remind(event, ctx):
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"), text="This report is still open."
    )
```

Nothing in a policy is substituted in before it runs. The channel comes from
`ctx.config`, like every other deployment setting, so the file in the
repository is byte for byte the file that executes -- which is also why the
same file rehearses in the sandbox and installs into Slack.

`ctx.store` is policy-wide; `run.state` is the same API with a run as its
owner. `ctx.config` is read-only and pinned to the revision. State values are
JSON, and `increment`, `setdefault`, `update` and `append` are atomic.
Namespace views (`ctx.store.namespace("reports")`) stay inside the same
owner's scope.

## Where a filter's fields come from

`ctx.on(event_type=, handler=, where={...})` registers a policy listener;
`run.on(...)` registers one that lives only as long as the run.

**Every `where` field is a path on the event object the handler receives.**
That is the whole rule, and it is why the `data.` prefix is there:

| in the filter | in the handler | what it is |
|---|---|---|
| `"data.channel_id"` | `event.data["channel_id"]` | the platform's own payload |
| `"data.text"` | `event.data["text"]` | the platform's own payload |
| `"author"` | `event.author` | the engine's: `member`, `bot` or `system` |
| `"actor_id"` | `event.actor_id` | the engine's: who did it, platform id |
| `"mode"` | `event.mode` | the engine's: observed, requested, executed |

`data` is one Slack message as Slack sent it, normalized by the integration
and otherwise untouched; the manifest lists the fields per event type. The
unprefixed fields are the engine's own and mean the same thing on every
platform. Keeping the prefix is what makes that difference visible in the
filter, and it means there is exactly one spelling to learn: if the handler
reads `event.data["thread_id"]`, the filter says `"data.thread_id"`.

A filter takes **one operator per field**, and each one is named as the
predicate it is:

| operator | true when |
|---|---|
| a bare scalar | the field equals it, same type and same case |
| `{"one_of": [...]}` | the field equals one of these |
| `{"is_not": value}` | the field does not equal it (also takes a list, for none-of) |
| `{"starts_with": text}` | the text begins with this, same case |
| `{"starts_with_any_case": text}` | the text begins with this, any case |
| `{"contains": text}` | this appears anywhere in the text, same case |
| `{"contains_any_case": text}` | this appears anywhere, any case |
| `{"exists": true/false}` | the field is present (or absent) at all |

Matching is case-sensitive unless the name says `any_case`, because an id that
differs in case is a different id, while a command somebody typed is not.
Nothing folds case invisibly, and nothing is abbreviated: `one_of` was `in`,
which in Python means substring on strings and so read as a second
`contains`; `is_not` was `not`, which read as negating something; and the
`any_case` pair was `iprefix`/`icontains`, where the `i` is grep's convention
and nobody else's.

An operator this engine does not recognise **fails** its condition rather than
passing it, so a filter stored by an older version stops working loudly
instead of matching everything.

Equality conditions are indexed in `SubscriptionFilter` and pruned by the
database, so a channel with many listening policies does not load all of them
for every message. The other operators run in `events.matches()` afterwards, on
an already small set. That makes the index only ever conservative: it may leave
in a subscription `matches()` rejects, never remove one it would accept.

Deliberately unsupported: regular expressions (a pathological pattern would run
for every event with no capability check in front of it), numeric comparison,
cross-field tests, and anything reading state. The test for a new operator is
whether it can be decided from the event alone, in constant time, with no I/O.
A filter is not meant to carry the policy's logic -- it decides whether the
handler is worth waking.

Repeated registration with identical owner/revision/conditions is idempotent;
two different runs are two distinct subscriptions.

`run.schedule(delay_seconds=, handler=)` binds a timer to the run;
`ctx.schedule(...)` uses the current run when a delivery is inside one.
Completing or cancelling a run removes its listeners and cancels its pending
timers, which is why no example tracks a timer id; pausing preserves both.
`run.cancel_timer(timer_id)` drops a single one early -- on the same object
that scheduled it. There is no `await`-based suspended execution and no
implicit periodic check.

## Optional voting

`run.open_vote(target=, title=, options=, ballot_format=, scale=, reveal=, eligible_voters=None)`
returns a vote with an `id`, `.on(event_type=, handler=)`, `.results()`, `.ballots()`
and `.close()`. Vote handlers receive `vote.changed` or `vote.closed` with the bound
`ctx.run`; the event carries **only ids, not the tally**, so a handler re-reads
`ctx.get_vote(vote_id=event.data["vote_id"]).results()` rather than trusting a number
that was true when the event was queued. The `vote_id` is on the event because the
voting feature puts it there (`features/voting.emit_vote_event`) -- nothing else in
the engine knows what a vote is. Results are raw numbers; thresholds, ties,
winners and approvals are script decisions. Several votes can coexist in one run --
that is how a multi-round election stays one run.

There are **two ballot formats, not four**. The retired engine had `SelectVote`,
`BooleanVote`, `ChoiceVote` and `NumberVote`; three of those are the same format.
`BooleanVote` is a choice between two options, `ChoiceVote` a choice among several,
and `NumberVote` one number with no options to attach it to. Only `SelectVote` was
structurally different -- it stored a candidate *and* an option per row, i.e. a value
for each option.

| `ballot_format` | the voter is asked to | `Ballot.value` | `results()` |
|---|---|---|---|
| `"choose_one"` (default) | pick one option | the option | voters per option |
| `"score_each"` | give every option 1..`scale` | `{option: number}` | sum per option |

Each format is named for the instruction the voter gets, because that is the only
thing that differs between them. The model field is `ballot_format` and not
`ballot`, because `vote.ballots` are the ballots people cast, and a singular one
letter away from a plural meaning something else is a trap.

`reveal="live"` (the default) shows the channel the tally as it changes;
`reveal="at_close"` shows only how many have voted until the vote closes, and
then the split, in the same message. A running count is sometimes the point --
a show of hands -- and sometimes the opposite of it: with a deadline or a
threshold, the last voter can see whether their ballot decides the matter.
This is display only. `vote.results()` always returns the real numbers,
because the policy has to count in order to decide.

A `choose_one` voter is told privately what they have on record -- "Recorded:
you chose *yes*" -- through Slack's ephemeral message. A vote is a single
channel message shown to everyone, so it cannot highlight each person's own
selection; without the private line, a button press gave no feedback at all.
Policies do not arrange it and cannot turn it off.

`vote.message_id` is the message the vote lives in, so an outcome can reply
in its thread (`ctx.post_message(..., thread_id=vote.message_id)`) instead of
adding another line to the channel.

A `score_each` vote is one button, *Rate each option*, which opens a **modal**:
a private form with a row of scores per option, pre-filled with whatever that
person already submitted. A form is the only Slack surface that can show a voter
their own current selection, and it is read as a whole: submitting replaces that
voter's ballot (`record_ballot(..., replace=True)`), so a row left blank is a row
not rated rather than a row scored zero. The form is its own receipt, so there is
no ephemeral line for it. The modal needs the `trigger_id` from the button press
and expires about three seconds later, which is why interactivity forwards it
(`vendor/metagov/.../slack/handlers.py`) and why the submission comes back as a
`view_submission`, not a `block_actions`.

Ranking is `score_each` read as a ranking: the engine sums, and Borda, range voting
and "highest average" are all readings of the same numbers, which is the policy's
choice to make. `vote.ballots()` returns the raw ballots for a policy that wants to
compute its own -- `07_scored_budget` funds by highest average, not by the sum, so
an option two people loved beats one that five people found tolerable.

The [two-round election example](../policykit/coding_agent/examples/03-election.json)
contains a complete script and scenarios. Its primary and final polls use the same
Slack provider as deployment; simulation replaces only platform transport.

## Permissions and governance requests

Default capabilities allow own-policy/run state, subscriptions, scheduling, platform
reads/messages and voting. Other operations require an explicit `action:<codename>`
grant. The coding agent reports literal operation grants for review before install.
A new revision cannot enlarge its current policy's grants at runtime. No state
interface accepts another policy ID or offers a query over completed runs.

`ctx.request` exists only for an explicit governed action assigned to this policy,
and it only reports: `.id` and `.status`. Deciding it is `ctx.approve()` or
`ctx.reject()`, which decide that action once and raise for an ordinary
observation. There is one spelling, not two: things a policy DOES are flat verbs
on `ctx`. These decisions do not complete a run. To reject a report or a vote,
store that domain outcome in state; to moderate a message, invoke an explicitly
granted platform operation.

Administrators can read/set authority assignments at
`GET/PUT /api/app/policies/<id>/authority` with `{"action_types": ["constitution.*"]}`
or specific qualified names such as `constitution.policykitadduserrole`. Competing
assignments are rejected instead of resolved by policy order.

## How a policy is written: one shape

These rules exist so that a reader of any policy already knows what they are
looking at, and so that the coding agent has one pattern to follow rather than
a history to remember. They are enforced where enforcement is cheap, and
documented in the runtime manifest under `conventions`.

**Every handler takes exactly `(event, ctx)`.** Event handlers, vote handlers
and timer callbacks alike. A timer's `event` is the occurrence it was scheduled
from -- `ctx.schedule()` records it -- or `None` when there was none. Arity is
checked at registration, so a wrong signature is an install error naming the
function, not a `TypeError` when the timer fires two days later.

`ctx.schedule()` therefore takes **no saved arguments**. They used to exist,
and they were the only reason callbacks had a different signature, for the sake
of data that belongs in `run.state` anyway -- state survives restarts, is
readable afterwards, and is already where the rest of the process keeps what it
knows.

**A function handed to the engine is always the `handler` argument**, never
`func` or `callback`.

**Listener calls are `(event_type, handler, where)`, in that order** -- `ctx.on`,
`run.on`, `vote.on`. The same three things always read the same way round.

**Things the policy DOES are flat verbs on `ctx`:** `post_message`,
`create_channel`, `open_vote`, `get_vote`, `schedule`, `on`, `execute_action`.
**Things it reads or holds are namespaces:** `ctx.store`, `ctx.config`,
`ctx.run`, `ctx.request`. This is why `ctx.votes.open()` is now
`ctx.open_vote()`: the old name read as a collection of every vote the policy
ever held, and it never was one -- it was a verb wearing a noun's clothes.

**Say what you mean, not how the platform encodes it.** A filter asks
`{"author": "member"}`, not `{"data.bot_id": {"exists": False}}` plus
`{"actor_id": {"not": ""}}`. `author` is derived by the engine from a
normalized `is_bot` that each integration sets, and it has three values:
`member` (an identified community member), `bot` (any app, including this
policy's own output) and `system` (no actor -- a channel join, a topic
change). It is plain equality, so the database prunes on it, which the
`exists` form could not do. The `exists` and `not` operators remain for
genuine use.

**There is one noun called run.** `ctx.run` is the run this delivery belongs
to, or `None`. Starting one is `ctx.start_run(label=...)` and reopening one is
`ctx.get_run(run_id=...)` -- flat verbs, like `open_vote`. The old `ctx.runs`
was a different kind of object one letter away from `ctx.run`, which is a
trap, and there is still deliberately no way to enumerate a policy's runs.

**A key/value call takes `key` first**, and **everything is called with keyword
arguments.** The second rule is not pedantry: adding `ballot_format` to
`open_vote` silently changed the meaning of every positional call that passed
`eligible_voters` fourth. `tests/test_architecture_audit.py` now fails if the
three spellings of that signature drift apart again.

## Messages with parts

`ctx.post_message(target_id=, text=, blocks=None)`. `text` is always required:
it is the notification, and what a client that cannot render blocks shows
instead, so it has to stand alone. `blocks` is a small platform-neutral
vocabulary in `policyengine/messages.py`, validated by the engine and rendered
by the adapter -- `integrations/slack/runtime.py:render_blocks` is the only
place Slack's Block Kit appears.

| type | holds | Slack |
|---|---|---|
| `heading` | one short title line | `header` |
| `text` | a paragraph; mention and emphasis markup passes through | `section`/`mrkdwn` |
| `fields` | `{label: value}` pairs, side by side | `section` with `fields` |
| `divider` | a rule | `divider` |
| `note` | small print: which policy, which run, who to ask | `context` |

Five types, because those are what a decision needs: what was decided, by how
many, on whose request, by when. Block Kit is far richer; adding a sixth type
should require a governance reason. Scenarios assert on structure with
`message_block: {type, contains}`, and the rehearsal sandbox renders through
the real Slack translator, so a block the deployment would reject fails in
rehearsal too.

## Diagnostics: reading a failure

The engine records every attempt to run script code, without the script asking.
One `PolicyDiagnostic` row per install, event handler and timer, carrying the
revision, handler, run, duration, and -- when it raised -- a traceback narrowed
to the policy's own lines **with the source text of each line**. A policy
script is compiled from a string, so an ordinary Python traceback shows its
line numbers with no text; `policyengine/diagnostics.py` fills the text back in
from the revision.

It also records the opposite failure: a subscription that was one filter
condition short of firing, with the field, the operator, what the filter wanted
and what the event actually carried. That is the answer to "my policy did
nothing", which is otherwise unanswerable from outside the process. Two guards
keep it from becoming noise -- exactly one condition may have failed, and for a
text operator the event must already match at least half of what the filter
wanted. Without the second guard, seven policies sharing one channel wrote
seven rows for every message; with it, `pk vot` writes one row, naming the
policy that wanted `pk vote`.

### Reading them

```
manage.py policy_diagnostics --failures            # errors, newest first
manage.py policy_diagnostics --policy 12 --limit 5
GET /api/app/agent/diagnostics?policy=12&status=error
```

Both go through `diagnostics.report(...)`, filtered by `policy`, `run`,
`status` (ok/error/skipped), `phase` (install/event/callback/match) and
`since`. Each row carries five pointers (`policy`, `revision`, `revision_id`,
`run`, `event`, `handler`), the outcome (`phase`, `status`, `duration_ms`),
the failure (`error`, `traceback`, and `source` as `[{line, text,
function}]`), and a `detail` object whose contents depend on the phase: the
event type and mode for an event, `scheduled_for` for a timer, and for a near
miss the condition that failed next to the whole filter it came from.

**Two kinds of reader, two orderings.** A screen wants the newest rows and one
page, which is the default. A program wants to tail, and passes
`oldest_first=1` with `since` set to the `at` of the last row it saw, asking
again while it keeps receiving full pages. Tailing newest-first loses rows
silently: if more arrive than fit in `limit`, the cursor advances past ones
the reader never saw. The order is a separate argument rather than inferred
from `since`, because a reader's first call has no cursor yet.

**Nothing reads the live records yet.** The coding agent reads its *rehearsal*
report, and the install endpoint hands back the install diagnostic in its
error body, but once a policy is installed nothing watches it: an agent run is
a one-shot task that has already finished, and no screen shows these. The rows
are written and kept; the reader is the part that is missing, and this is the
surface it should be written against. Whoever builds it should know that a
repair cannot simply reinstall -- installing cancels every run in flight, so a
fix to a live policy has to be proposed rather than applied.

A rehearsal report carries the same records as `scenario.diagnostics` and
`scenario.near_misses`, so the sandbox and the deployment explain a failure the
same way. `.local/rehearse-live-tests` prints both.

Rows are capped per policy (`DIAGNOSTICS_TO_KEEP_PER_POLICY`, default 500) and
trimmed by a beat task; near-miss recording can be turned off with
`POLICYKIT_RECORD_NEAR_MISSES=0`. This is debugging output, not an audit trail.

`ctx.log(message, level)` still exists, for what only the policy knows -- "no
quorum yet, waiting". Nothing a script logs is needed to see that it failed.

## Publishing and migration

Saving a draft never runs code. Installation runs `setup(ctx)` inside a transaction,
allows registration/state initialization and reads, and rejects external effects.
An immutable `PolicyRevision` pins code/configuration/grants. `EventSubscription`
rows are the only routing table; `script_runtime.registered_handlers(policy)`
derives the per-event handler summary from them for display, and is not stored.

**There is no upgrade path from the staged engine, deliberately.** Its tables
(`Proposal`, `DataStore`, the four typed vote tables) and the `legacy_*` columns
that pointed at them are dropped, and the migration chain that preserved them has
been squashed to one `0001_initial` per app. The schema files now describe the
schema as it is, instead of a journey through a design that no longer exists.
A database created by the old engine cannot be migrated forward: install fresh and
reinstall the policies with `manage.py install_script_policies`.

Tests use `manage.py test tests webapi coding_agent constitution`, and now run on
SQLite as well as PostgreSQL -- the squash removed the one migration that called a
PostgreSQL-only function. The `ctx.store` row-locking tests skip on SQLite, which
allows one writer at a time and so cannot reproduce the race they rule out. The examples in `policy_examples/live` each ship a
scenario file in `policy_examples/live/scenarios/`; `.local/rehearse-live-tests`
runs the whole ladder in the sandbox -- no Slack, no credentials -- and prints
the engine's diagnostics for anything that fails. See [runtime-architecture.md](runtime-architecture.md)
for lifecycle, dependency boundaries and execution limits.

`Vote`/`Ballot` are optional feature records in
`policyengine/features/models.py`, and they are the only ballot tables that exist.
Current dashboard responses contain `runs` and `action_requests` only.
