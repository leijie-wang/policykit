# PolicyKit

Online platforms mostly offer one kind of governance: top-down, admin-and-mod,
punitive. PolicyKit lets a community **author its own governance** instead —
write a policy, install it, and it governs that community's platform from then on.

It builds on [Metagov Gateway](https://gateway.metagov.org/) for platform
authentication, API transport and webhook verification. Slack is the implemented
platform on this branch; Reddit, Discourse, Discord, GitHub, Loomio and Open
Collective have integrations in the tree at varying maturity.

Background: the team's ACM UIST 2020
[paper](https://policykit.org/static/policyengine/pdf/policykit_uist2020.pdf)
and [video](https://vimeo.com/446531759).

## What a policy looks like

One Python script. It registers which events it cares about; the engine routes
matching events to the functions it names.

```python
def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.text": {"starts_with_any_case": "pk vote"},
            "author": "member",       # not a bot, so this never answers itself
        },
    )


def start(event, ctx):
    run = ctx.start_run(label="Single-voter decision")
    run.state.set(key="channel", value=event.data["channel_id"])
    vote = run.open_vote(
        target=event.data["channel_id"],
        title="Adopt the proposal?",
        options=["yes", "no"],
    )
    vote.on(event_type="vote.changed", handler=changed)


def changed(event, ctx):
    vote = ctx.get_vote(vote_id=event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < int(ctx.config.get("threshold", 1)):
        return
    vote.close()
    winner = sorted(counts, key=lambda option: -counts[option])[0]
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Vote closed. Result: {winner} ({counts})",
    )
    ctx.run.complete()
```

That is [`policy_examples/live/02_single_vote.py`](policy_examples/live/02_single_vote.py)
with its comments trimmed; the file itself is what the test suite runs.

## Start here

**Read [docs/engine-overview.md](docs/engine-overview.md)** — one page on what a
policy is, what runs it, and which file answers which question.

**Then run the examples.** No Slack, no credentials, no accounts:

```sh
python3 scripts/dev.py setup                       # venv, PostgreSQL cluster, npm install
.local/venv/bin/python scripts/rehearse_examples.py   # 21 scenarios, 7 policies
```

Those seven policies in [`policy_examples/live/`](policy_examples/live) are the
executable documentation of the authoring API — a ping, a vote, a timer, a
deadline, a runoff election, a moderation case and a scored budget. Each ships
scenarios that drive it end to end.

**Then the local playground**, a browser UI with no platform attached:

```sh
python3 scripts/dev.py up
```

Open <http://localhost:5173> and choose **Open local playground**. For a real
Slack workspace through ngrok, see
[docs/slack-local.md](docs/slack-local.md), which is a start-to-finish runbook.

For containers:
`POLICYKIT_HTTP_PORT=5174 docker compose -p policykit-refactored up --build -d --wait`,
then <http://localhost:5174>.

## Testing

```sh
.local/venv/bin/python policykit/manage.py test tests webapi coding_agent constitution
```

Runs on PostgreSQL or SQLite. On SQLite the five `ctx.store` row-locking tests
skip, because SQLite allows one writer at a time and cannot reproduce the race
they exist to rule out.

## Layout

| Directory | What it is |
| --- | --- |
| `policykit/policyengine/` | The engine. [Its README](policykit/policyengine/README.md) maps the package file by file. |
| `policykit/policyengine/features/` | Optional, capability-gated additions with their own tables. Voting is the only one. |
| `policykit/integrations/` | One directory per platform: an adapter in, operations out. |
| `policykit/coding_agent/` | Generating a policy from a description, testing it against the real runtime, installing it only if it passes. |
| `policykit/webapi/` | The API the React frontend uses. |
| `frontend/` | The React app, including the policy-authoring UI. |
| `policy_examples/live/` | The seven worked examples and their scenarios. |
| `docs/` | [Documentation index](docs/README.md). |
| `vendor/metagov/` | The checked-in Metagov gateway this branch builds against. |

## Where to contribute

Two areas are live work with clear seams:

- **Authoring UI** (`frontend/`, with
  [docs/policy-authoring-frontend.md](docs/policy-authoring-frontend.md) and
  [docs/policy-authoring-backend.md](docs/policy-authoring-backend.md)) — how a
  person describes the governance they want and reviews what was generated.
- **Coding agent** (`policykit/coding_agent/`, with
  [docs/coding-agent.md](docs/coding-agent.md) and
  [docs/generated-policy-api.md](docs/generated-policy-api.md)) — generation,
  scenario testing against the actual runtime, and the repair loop. The engine
  already records every failure as a `PolicyDiagnostic` with its source lines;
  nothing reads those records yet, and wiring them into repair is open work.

Adding a platform is a third, well-bounded option: one adapter, plus a
two-method voting provider if the platform should render polls.

Read [docs/known-issues.md](docs/known-issues.md) first. It lists three
inherited authentication and authorization flaws that make this unsafe to
expose to the internet as it stands, plus the engine's known concurrency gap.
