# The engine in one page

For someone joining the project who has not read the code. It explains what a
policy is, what runs it, and where to look next. Deeper material:
[script-policies.md](script-policies.md) for the authoring API,
[runtime-architecture.md](runtime-architecture.md) for boundaries and limits.

## Three words

**Policy** — an editable draft. It holds Python source and per-install settings.
It is *never executed*.

**PolicyRevision** — an immutable publish. Installing a policy freezes its code,
its configuration and its permissions into a revision. This is what runs.

**PolicyRun** — one governance process. A vote on one proposal, one review of one
report. It owns its own state, its own listeners, its own timers, and it ends.

A community has a few policies. A policy accumulates revisions as it is edited.
A revision starts many runs. The separation is the point: you can edit a policy
while three of its runs are in flight, and nothing they do changes.

## A policy is a script, not a form

Earlier versions of PolicyKit asked authors to fill in six named blocks —
`filter`, `initialize`, `check`, `notify`, `pass`, `fail` — and the engine called
them in a fixed order. That order was the governance model, and anything it did
not express could not be written.

A policy is now one Python module with functions the author names, plus a
`setup(ctx)` that says what to listen for:

```python
def setup(ctx):
    ctx.on("slack.message", "start", where={"data.text": {"starts_with": "pk vote"}})

def start(event, ctx):
    run = ctx.start_run()
    vote = run.open_vote(event["data"]["channel"], "Approve?", ["yes", "no"])
    vote.on("vote.changed", "tally")

def tally(event, ctx):
    vote = ctx.run.get_vote(ctx.run.state.get("vote_id"))
    if vote.results()["yes"] >= ctx.config["threshold"]:
        ctx.post_message(ctx.run.state.get("channel"), "Approved.")
        ctx.run.complete()
```

The old blocks map onto ordinary things: `filter` is the `where=` dict,
`initialize` is `setup`, `check` is Python, and `pass`/`fail` are whatever the
author decides to do. No block is reserved, and no order is implied.

## How anything happens: events

Everything enters as an event. A Slack message, a button click, a webhook, a cast
ballot — each becomes one row, recorded whether or not any policy was listening,
which is why "nothing happened when I typed that" is an answerable question.

Routing is one table. Every `ctx.on(...)` writes an **EventSubscription**: an
event type, a handler name, and optional conditions. When an event arrives the
engine finds the subscriptions it satisfies and calls those handlers. There is no
other dispatch path and no registry to keep in step.

Two properties worth knowing:

- **Conditions are deliberately weak.** Equality, membership, prefix, contains,
  exists. No regular expressions (a pathological pattern would be evaluated for
  every event, before any permission check) and no arithmetic or cross-field
  tests (each one invites `and`/`or` nesting until the filter is a worse Python
  than the handler it was meant to keep small).
- **Platform payloads live under `data.`** — `data.channel_id`, not
  `channel_id`. That prefix is a boundary, not a style: a forged `author` key in
  an incoming payload lands as `data.author` and cannot impersonate the engine's
  own notion of who acted.

Delivery is claimed before the script runs, in a row unique per
(event, subscription). The claim is committed even when the handler raises, so a
retried webhook cannot count a vote twice, and "ran and failed" never looks like
"never ran".

## Features: optional, and the engine does not know them

Voting is not built in. It is a **feature**: capability-gated, owning its own
tables, and never imported by the engine — the dependency runs feature → engine
and never back. A policy that does not ask for `voting` cannot reach it.

The engine stores ballots and sums them. It has no majority rule, no quorum, no
winner. Borda, range voting, instant runoff and "highest average" are all
readings of the same numbers, and **which reading a community uses is the
policy's decision, not the engine's**. `results()` sums; `ballots()` hands back
the raw rows for a policy that wants its own arithmetic.

There are two ballot formats, not four: pick one option, or give every option a
number. A ranking is a scoring; approval voting is scoring with a scale of two.

## Platforms: where it happens, and nothing more

An integration supplies an adapter: a way in for events and a way out for
actions. The engine imports no platform code; integrations register themselves.

For voting, the platform supplies a **provider** with two methods — build the UI,
re-render it. The voter interface lives entirely on the platform: a Slack vote
*is* one channel message with buttons, re-rendered in place as ballots arrive.
PolicyKit stores an opaque `binding` identifying that message and never reads
inside it. **PolicyKit owns the numbers; Slack owns the pixels.** Adding a
platform means writing one adapter and, for voting, one two-method provider.

## What it records

Every entry into a policy's own code goes through one function, which records the
outcome either way: a **PolicyDiagnostic** row naming the phase (`install`,
`event`, `callback`, `match`), the status, the revision, and on failure the
exception with the source lines around it — refilled from the revision, because a
policy compiles from a string and so has no file on disk to read.

These records exist so that a failure is legible to a *program*, not only to a
person reading a screen. Nothing consumes them yet; wiring them into the coding
agent's repair loop is open work.

## Where to look

| question | file |
|---|---|
| What can a policy script call? | `policyengine/runtime_context.py` |
| How is an event matched to handlers? | `policyengine/events.py` |
| What happens when an event arrives? | `policyengine/engine.py` |
| How is a policy installed and executed? | `policyengine/script_runtime.py` |
| What does voting store and sum? | `policyengine/features/voting.py` |
| How does Slack render a vote? | `integrations/slack/voting.py` |
| What are the tables? | `policyengine/runtime_models.py` |

Seven worked examples live in `policy_examples/live`, each with a scenario file
that runs without Slack or credentials:

```sh
.local/venv/bin/python scripts/rehearse_examples.py
```

That is the fastest way to see a policy run end to end, and the right place to
add one.
