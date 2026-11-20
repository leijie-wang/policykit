# Coding agent

The Django app connects Kevin’s authoring interface to complete PolicyKit scripts.
One requested run generates code and scenarios, tests them in PolicyKit’s actual
runtime, and optionally makes one repair using the same assertions. Supplied
scripts and scenarios work without model calls. Installation is a separate,
explicit administrator action after a passing report.

## Flow and ownership

1. The authoring API turns the conversation and reviewed blocks into a policy
   specification. Django supplies the connected Slack workspace, channel IDs and
   role names; the browser cannot override that identity or submit credentials.
2. `POST /api/app/agent/runs` saves an `AgentRun` and queues its ID. The dedicated
   `coding_agent` Celery worker generates against the current runtime manifest.
3. `runner.py` launches `simulation.py` in a subprocess. It creates a disposable
   SQLite database from the current Django models and uses the actual script
   compiler, subscription dispatcher, runs, scoped stores, voting provider and scheduled-callback task. A simulated
   Slack adapter records messages/actions and reaction state; a virtual clock
   advances one-shot callbacks. There is no replica engine or `pk-sandbox` import.
4. The report and exact script are saved with a code hash and runtime fingerprint.
   Kevin’s code dialog displays the result. Saving a draft does not install it.
5. `POST /api/app/agent/runs/<id>/install` with `{ "confirm": true }` installs that
   exact artifact in its original community. It requires administrator access,
   CSRF, passing scenarios, unchanged runtime/code and the same Slack workspace.
   Repeated requests return the existing policy. Failed setup rolls back the
   database; the installation adapter prevents setup from sending Slack messages
   or moderation actions. Side effects belong in event handlers or callbacks.
6. Subsequent Slack events and scheduled work use the same PolicyKit runtime,
   with the real platform adapter. Scenario execution itself never contacts Slack.

Generation currently supports Slack platform policies registered for
`message_posted` and `member_joined_channel`. Timed votes can read simulated
reactions. Constitutional policies remain editable as scripts but are outside
this generated-installation workflow. Installing a new run creates a new policy;
review existing policies before installing overlapping rules.

## Files

- `views.py`, `urls.py`: authenticated, community-scoped run/install APIs.
- `models.py`: durable inputs, reports, captured community context and installation.
- `tasks.py`: enqueue after commit and consume the dedicated coding queue.
- `runner.py`: model calls, bounded repair and subprocess execution.
- `contract.py`: runtime identity, fingerprint and scenario schema.
- `simulation.py`: actual-runtime rehearsals with simulated platform effects.
- `context.py`, `installation.py`: connected-community facts and installation adapter.
- `examples/`: supplied scripts and fixtures; `test_connection.py`: connected tests.

The temporary Brian adapter, replica-engine bind mounts and
`POLICYKIT_SANDBOX_SOURCE` setting are removed. The adjacent checkout is now a
reference only. There is no separate agent HTTP server or service token.

## Configuration and limits

`scripts/dev.py up` starts both governance and coding workers. Live generation
requires `POLICYKIT_AGENT_LIVE_ENABLED=1` and backend provider configuration; see
[authoring configuration](policy-authoring-backend.md). Opening a policy, saving a
draft, or loading a sample never makes a model call. One generation may include
specification generation, code/scenario generation, and at most one code repair.

Each rehearsal receives a clean environment without provider, database or Slack
credentials. Socket connections are disabled, and execution has a 45-second
limit. RestrictedPython plus a subprocess is not an operating-system sandbox for
hostile code. This remains a trusted local development workflow. Passing scenarios
shows the tested behavior; it does not establish the correctness of the governance
design, Slack permissions, or every possible event.

`contract.py` describes supported event/assertion shapes, and the supplied JSON
examples show both passing and ignored-message cases. Test scenarios cannot execute
Python expressions. Timed reaction fixtures must reference the actual simulated
message ID (`bot-1`, etc.), matching what the script receives from `post_message`.

## Validation

`python manage.py test tests webapi coding_agent --noinput` checks migrations,
access boundaries, the supplied examples, timers and message identities, failure
reports, repair limits, immutable installation and real Slack event routing with
a simulated adapter. Automated tests mock the model and never send Slack messages.
Browser tests in `frontend/e2e/policy-authoring.spec.ts` check generation, draft
saving, explicit installation and disabled installation after failed scenarios.


Runtime v2 separates execution status from governance outcomes. Rehearsal and install
share the tested configuration and requested capabilities. The two-round election
sample exercises multiple polls in one run. See [the generator contract](generated-policy-api.md)
for the supported scenario assertions; old `proposal_status` fixtures need rewriting.
