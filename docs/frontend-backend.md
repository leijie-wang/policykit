# React frontend and local PolicyKit backend

This branch replaces Django-rendered product pages and separate React mounts with
one React + TypeScript application. It retains Kevin's dashboard, member table,
activity log and About page, and adds policy review, local replay, community roles,
platform setup and a coding-agent workbench. The Pika workflow authoring system is
retired separately; see [Pika retirement](pika-retirement.md).

```mermaid
flowchart LR
  Browser[React frontend :5173] -->|Session and CSRF; JSON API| Django[Django :8000]
  Django --> DB[(PostgreSQL)]
  Django -->|Internal token| Agent[Agent service :8001]
  Agent --> Brian[Brian's pipeline in a subprocess]
  Django --> Kevin[Kevin's deployed policy runtime]
  Kevin --> Adapter[Platform adapter]
  Worker[Celery worker and beat] --> DB
  Worker --> Kevin
```

## What belongs where

| Component | Responsibility | Starting point |
| --- | --- | --- |
| React | Pages, forms, navigation, result display | `frontend/src/App.tsx`, `frontend/src/pages/` |
| Django | Login, authorization, community records, governed changes, saved agent runs | `policykit/webapi/`, existing `policykit/policyengine/api_views.py` |
| Agent service | Brian's generation and scenario pipeline; backend provider configuration | `agent/app.py`, `agent/worker.py` |
| Policy runtime | Installed scripts, registrations, proposals, persistent state, callbacks | `policykit/policyengine/script_runtime.py`, `generated_engine.py` |
| Platform integrations | Real community events and platform operations | `policykit/integrations/` |

The browser uses relative `/api/...` requests. Vite proxies these and OAuth
callbacks to Django, keeping sessions and CSRF on one browser origin without
loosening CORS. Django never needs the frontend build to serve its API. Legacy
`/main/...` product URLs redirect to React. Django admin and API documentation
remain backend utilities.

Brian's checkout is reused through `POLICYKIT_SANDBOX_SOURCE`, tested at `6889d02`.
It has its own module named `policyengine`, so it runs in a separate process from
Django. The browser cannot submit provider credentials. Agent results are saved
in Django under their community; another community cannot read them. Runs that
were still executing when the agent restarts become failed when next polled.

## Start the tested native stack

Prerequisites: Python 3.11, Node 22 or newer, npm, PostgreSQL 16/17 tools, Redis,
and Brian's `pk-sandbox` repository beside this checkout. On macOS the launcher
also searches the Homebrew PostgreSQL paths. No AWS or platform credentials are
needed for the default playground.

From this repository root:

```sh
# Only needed if Brian's checkout is somewhere else:
export POLICYKIT_SANDBOX_SOURCE=/absolute/path/to/pk-sandbox

python3 scripts/dev.py setup
python3 scripts/dev.py up
```

Open **http://localhost:5173** and choose **Open local playground**.

The launcher creates an isolated virtual environment, PostgreSQL cluster and
random local secrets in ignored `.local/`. It runs the frontend on 5173, Django
on 8000, the agent on 8001, PostgreSQL on 55440, and Redis on 56379, all bound to
loopback. It also starts a Celery worker and beat. Existing databases and services
are not used. The demo seed is idempotent and preserves existing script edits,
policy activation state, proposals and run history.

```sh
python3 scripts/dev.py status
python3 scripts/dev.py down
python3 scripts/dev.py up
```

Logs live in `.local/{frontend,backend,agent,worker,beat,redis,postgres}.log`.
`down` stops only recorded processes whose start time still matches and the
PostgreSQL cluster under `.local/postgres`. Do not run two copies of the local
stack on the same ports.

## Try the two execution paths

1. **Policies → Message review:** replay a message containing `spam`, then a
   normal message. Kevin's runtime records a failed/passed proposal and updates
   `last_message`. Removal and recovery go through constitution actions.
2. **Policies → Report acknowledgements:** replay `report: an example issue`.
   The local platform adapter records the response and increments saved state.
   Nothing is sent to Slack.
3. **Policy workbench:** run either supplied sample. Report acknowledgements
   and moderator announcements each include two assertions-based scenarios.
   Inspect the Run and Report tabs, edit the script, and rerun. Results persist
   in Recent runs, including failures.
4. **Members:** inspect the three demo members, create a role, and assign it.
   **Settings → Integrations** shows the connection catalog; live connections
   are disabled in this isolated playground.

A run is marked failed when any scenario fails. The Report stage can still finish
and explain the failure; its completion does not mean that the assertions passed.

**The runtimes are not yet interchangeable.** Brian's scenario engine and Kevin's
installed-script engine use different context/action APIs. This branch deliberately
has no one-click deployment from Brian's workbench into Kevin's runtime. Installed
samples exercise Kevin's actual dispatcher with a local adapter; workbench samples
exercise Brian's actual orchestrator. A passing sandbox report is not evidence that
a generated script is compatible with PolicyKit's deployment contract.

## Enable generation later

Generation defaults to disabled. Configure the backend before restarting:

```sh
export POLICYKIT_AGENT_LIVE_ENABLED=1
export AWS_PROFILE=your-bedrock-profile
export AWS_REGION=us-east-1
# Optional: export POLICYKIT_AGENT_MODEL=your-model-id
python3 scripts/dev.py down
python3 scripts/dev.py up
```

The agent also accepts IAM environment credentials or `AWS_BEARER_TOKEN_BEDROCK`.
Keep them in the backend environment; never add them to frontend configuration.
This enables Brian's generation/revision path using his sandbox API. Live Bedrock
calls and real provider OAuth have not been exercised in this local validation.

The service runs trusted development scripts. A timeout and subprocess are not
isolation against hostile Python: Brian's runner uses ordinary `exec`. This local
stack and its demo login must not be exposed publicly. Kevin's runtime also retains
the previously identified sandbox and lifecycle issues; this frontend refactor does
not establish production readiness.

## Validation

With the native stack running:

```sh
DJANGO_SETTINGS_MODULE=policykit.local_settings .local/venv/bin/python policykit/manage.py test \
  webapi tests.test_policy_detail tests.test_pika_migration tests.test_engine \
  tests.test_policy_action_save tests.test_script_runtime tests.test_utilities --noinput

cd frontend
npm run build
npx playwright install chromium
npm run test:e2e
```

The backend suite covers migration data preservation, JSON policy detail,
community access boundaries, CSRF, role changes, local execution and agent-result
persistence. Browser tests exercise login/navigation, replay, removal/recovery,
both real scenario examples, failing scenarios and history across reloads. They
create local proposals and runs. No paid model calls or live platform actions occur.

This is a focused suite, not a claim that all legacy tests pass. Pre-existing
API-shape expectations, a starter-kit fixture and Metagov plugin schema drift
remain outside it. Live OAuth credentials and platform callbacks need separate
integration validation.

## Container alternative

`docker-compose.yml` now describes the same separate services without ngrok or a
public listener. It mounts Brian's checkout read-only and uses dedicated local
PostgreSQL/Redis volumes. `frontend/Dockerfile` uses npm and the standalone SPA;
`Dockerfile.local` uses the tested local Python dependency set.

```sh
# Stop the native stack first; both use ports 5173 and 8000.
python3 scripts/dev.py down
docker compose up --build
```

The Compose configuration is provided for development; container image builds
have not been validated here. The native launcher above is the verified route.
For a hosted deployment, serve `frontend/dist` with SPA fallback and reverse-proxy
`/api`, legacy `/main` and `/logout`, and OAuth callback paths to Django. Select non-demo settings, explicit
hosts and secrets, and resolve runtime isolation/compatibility before enabling
untrusted script execution. The old server setup guide predates this split.
