# Coding agent

This Django app owns the small generation/testing workflow: a user describes a
policy, the agent produces a script and scenarios, runs them, and can revise the
script based on failures. Supplied scripts and scenarios work without model calls.
It does not install policies or govern live community actions.

Paths below are relative to `policykit/coding_agent/`. See also the
[authoring API adapter](policy-authoring-backend.md).

## Structure

- `views.py` / `urls.py`: authenticated, community-scoped APIs, still available at
  `/api/app/agent/...` for the authoring page and scenario-test tools.
- `models.py`: durable `AgentRun` inputs, status, and reports. The existing database
  table is retained to preserve completed run history when moving from `webapi`.
- `tasks.py`: enqueue after database commit; execute on the `coding_agent` Celery
  queue. A dedicated worker keeps coding jobs separate from governance tasks.
- `runner.py`: the boundary for testing/generation implementations and time limits.
- `brian_adapter.py`: temporary reuse of Brian's `pk-sandbox` pipeline, tested at
  `6889d02`. This is the only module that imports his replica `policyengine`.
- `examples/`: supplied scripts and scenarios for local checks.

Brian's duplicate engine is temporary. The next integration step is to make the
runner exercise PolicyKit's engine and Kevin's bot-script runtime, with generation
using their actual API contract. A sandbox report currently demonstrates behavior
in Brian's replica, not deployment compatibility with PolicyKit. No extra copy of
the replica's governance models or API server is introduced in this app.

## Run

`scripts/dev.py up` starts the worker. To start just the coding worker with the
same configured Django environment:

```sh
python -m celery -A policykit worker --pool=solo --loglevel=info -Q coding_agent -n coding_agent@%h
```

Set `POLICYKIT_SANDBOX_SOURCE` to the existing `pk-sandbox` checkout. Missing that
checkout disables this temporary runner; the rest of PolicyKit can still start.
Enable live generation only with `POLICYKIT_AGENT_LIVE_ENABLED=1` in the backend
and worker environment. Configure AWS credentials/profile there, optionally
`AWS_REGION` and `POLICYKIT_AGENT_MODEL`. Browser credentials are rejected.

Each run launches a subprocess. Supplied-script runs receive no provider,
database, or Slack credentials. The subprocess is a process/import boundary, not
a security sandbox for hostile Python; Brian's runner uses ordinary `exec`.

The separate FastAPI server, internal HTTP client, and service token are removed.
Finished reports are database records. Failed queue submissions become failed
runs; interrupted runs time out when polled. No automatic paid retry is performed.

## Validation

`python manage.py test coding_agent webapi tests.test_slack_login tests.test_pika_migration --noinput`
checks queued-job behavior, access boundaries, migration preservation, both supplied
examples, a failing scenario, and credential filtering. Live model generation is
backend-configured and covered with mocked execution; it is not called by these tests.
