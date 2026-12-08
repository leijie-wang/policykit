# Run PolicyKit against a real Slack workspace

The `slack` launcher profile serves the React build and Django backend through
one ngrok HTTPS origin. It enables real Slack OAuth, disables demo login, and
uses `policykit_slack_scripts`, a separate database in the local PostgreSQL
cluster. The `policykit_local` demo database is untouched by it.

## Deploy from scratch

Everything below is one sequence, in order. Steps 3 and 5 are the only ones that
need a browser.

```sh
# 1. Dependencies, the PostgreSQL cluster, and the virtualenv. Once per machine.
python3 scripts/dev.py setup --profile slack

# 2. Start everything: Django, Celery worker and beat, Redis, the frontend
#    build, and the ngrok tunnel. Prints the public URL when it is ready.
python3 scripts/dev.py up --profile slack
```

3. Open the printed URL. Choose **Connect a community**, then **Connect with
   Slack**, and authorize as a workspace administrator. Complete the starter-kit
   selection. Then choose **Sign in with Slack**. (If ngrok shows a landing
   page, choose **Visit Site**.)

```sh
# 4. Install the seven worked examples into the connected workspace.
#    Pass a channel id to use something other than the default.
.local/install-live-tests

# Confirm what is listening, with each policy's configuration:
.local/check-live-tests
```

5. In Slack, type `pk ping` in that channel. The reply confirms the whole path:
   Slack event -> ngrok -> Django -> subscription match -> policy script ->
   Slack API.

Before step 1, keep `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`,
`SLACK_SIGNING_SECRET`, `SLACK_APP_ID`, `NGROK_AUTHTOKEN` and `DOMAIN` in the
git-ignored `.env` at the repository root. The Slack app needs three URLs
pointing at your ngrok origin: the OAuth redirect at `/auth/slack/callback`, and
both Event Subscriptions and Interactivity at `/api/hooks/slack`.

Day to day:

```sh
python3 scripts/dev.py status            # what is running
python3 scripts/dev.py restart           # after changing engine code
python3 scripts/dev.py down              # stop services and PostgreSQL
python3 scripts/dev.py reset --yes       # replace the database (see below)
```

**Restart before reinstalling policies.** A worker still holding the previous
engine code in memory matches events with the previous filter vocabulary, which
is how one `pk vote` once got answered by eight policies. `install-live-tests`
refuses to run against stale services for this reason.

## Current test setup

Verified November 15, 2026:

- Browser: <https://griffon-rare-gladly.ngrok-free.app/login>
- Test Slack app: <https://api.slack.com/apps/A04PUT99HR6>
- OAuth redirect URL: `https://griffon-rare-gladly.ngrok-free.app/auth/slack/callback`
- Event Subscriptions Request URL: `https://griffon-rare-gladly.ngrok-free.app/api/hooks/slack`
- Interactivity & Shortcuts Request URL: the same `/api/hooks/slack` URL.

These app/domain values come from the existing local `.env` and workspace
maintenance notes. Slack's saved app settings still need to be checked in its
dashboard. The legacy Metagov OAuth handler uses the app's default registered
redirect URL, so make the ngrok callback the first (or only) redirect URL on this
dedicated test app. See [Slack's OAuth documentation](https://docs.slack.dev/authentication/installing-with-oauth/).

On a fresh local database, choose **Connect** on the login page, then **Connect with Slack**,
authorize the app as a workspace administrator, and complete the starter-kit
selection. Then choose **Sign in with Slack**. A workspace installation saved
in another PolicyKit database does not automatically exist in this local one.
If ngrok shows its browser landing page, choose **Visit Site**.

Sign-in alone does not install the bot or create a local community. If the
workspace is not connected, the login page now explains this and highlights
**Connect Slack**. Cancellation, administrator requirements, and common OAuth
configuration errors also display a recovery message instead of a silent return
to the first page. Failed installations do not create partial PolicyKit communities.

## Which checkout serves Slack (updated December 6, 2026)

`.local/script-policy-dev` now runs **`repos/policykit`**, the main checkout on
`refactor/script-policy-only`. Verify after any restart:

```sh
lsof -a -p "$(pgrep -f 'manage.py runserver')" -d cwd -Fn
```

Until December 6 the launcher ran the detached worktree
`.local/worktrees/script-policy`, which had fallen five commits behind. That is a
trap worth understanding, because it produces false results rather than errors:
an edit in the main folder passes the test suite, passes rehearsal and passes any
check run from a shell there, while the webserver handling real Slack events runs
different code. The Slack vote fix in `cd8c0c7d` was "verified" that way and was
still broken in the workspace; the same `pk vote` failed as delivery #47 and
succeeded as #52 once the launcher was switched, with no code change between them.

The precondition the earlier note recorded — a reviewed database upgrade — was met
on December 6: `policykit_slack_scripts` was migrated onto this branch with a
backup in `.local/backups/2026-12-06-pre-refactor-migration/`.

The worktree is kept only for reference. Nothing runs from it, and it is detached
at `0eb617be`. `POLICYKIT_LOCAL_DIR` still pins the shared `.local`, so the
database, Redis queue, virtual environment and credentials are unchanged.

### macOS note

`pg_ctl` fails with "postmaster became multithreaded during startup" unless the
locale is set, so bring the stack up as `LC_ALL=C .local/script-policy-dev up`.
The isolated architecture demo uses its own Docker database and serves port 5176.

## Connected script-policy setup recorded November 16, 2026

The November 16 local tunnel setup ran the script-policy code from the linked
worktree `.local/worktrees/script-policy`. Its database is
`policykit_slack_scripts`, migrated from a copy of `policykit_slack_local`;
Redis database 2 holds its queues. The original database was preserved.
Existing Slack login sessions and integration settings were
copied; legacy staged rules are archived and inactive in the new database.

From the original repository root, use the ignored launcher for this checkout:

```sh
.local/script-policy-dev status
.local/script-policy-dev restart-authoring
# Full restart when no coding jobs or pending governance work need preserving:
.local/script-policy-dev restart
```

This wrapper sets `POLICYKIT_LOCAL_DIR` to the original `.local` directory so the
new checkout reuses the virtual environment, private configuration and process
records. Do not run the old checkout’s launcher while this stack is running.
Do not pass `--profile`: that resets the custom database/queue selection.

The original database dump and profile/process snapshot are under
`.local/backups/2026-11-16-script-connection/` with private permissions. To roll
back, stop this stack, restore the saved `profile.json`, and start the original
checkout with its unchanged `policykit_slack_local` database. Never point the old
code at this database, and do not expect to migrate the old one forward: the
staged engine's tables are gone and its migration chain is squashed. Install
fresh and reinstall the policies; see [the guide](script-policies.md).

A single live Bedrock generation check succeeded using the configured model and
actual connected channel IDs. All three runtime scenarios passed without a repair.
The result **Connection check (not installed)** is in Scenario tests. No policy
was activated and no live Slack message was sent. To try your own policy, use
Home → Policies → Add, describe it, review/generate, then explicitly install the
tested script. The bot must be present in the Slack channel you want to test.

## Start and stop

Prerequisites are the same as [the default local stack](frontend-backend.md), plus
a working ngrok client. Keep `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`,
`SLACK_SIGNING_SECRET`, `SLACK_APP_ID`, `NGROK_AUTHTOKEN`, and `DOMAIN` in the
ignored repository-root `.env`. Environment variables take precedence.

```sh
python3 scripts/dev.py up --profile slack
python3 scripts/dev.py status
python3 scripts/dev.py down
```

The selected profile is remembered in `.local/profile.json`; subsequent `up`
and `restart` commands reuse it. To switch a running stack, use
`python3 scripts/dev.py restart --profile slack`. Use `--profile demo` to select
the original playground. If that database contains migrations from a newer
branch, restore the matching code before starting it; do not remove migrations
or reset its data to switch profiles.

The launcher builds the frontend, starts the local services, and tunnels port
**5173**. The frontend proxies API/OAuth/webhook requests to Django on 8000.
Tunneling port 8000 alone would omit the standalone frontend. All service ports
remain bound to loopback. Slack mode uses Redis database 1 and HTTPS-only browser
cookies. Demo login and forced development login are disabled.

The launcher prefers `.local/bin/ngrok` when present, otherwise the executable
on `PATH`. The system version was rejected as too old during validation, so a
project-local copy was updated to 3.39.13. The system installation was unchanged.
OAuth traffic inspection is disabled in ngrok, and the legacy dependency's
token-response/request logging is suppressed. Credentials remain backend-only.

Logs are in `.local/`, including `ngrok.log`. `down` stops the recorded tunnel,
services, and isolated PostgreSQL cluster. Live model generation remains opt-in.

## Validation performed

- Fresh database migrations and frontend build passed.
- Eighteen web API/OAuth tests passed in a separate temporary test database.
- Public React login and connection pages render in a browser.
- OAuth initiation redirects to Slack with the configured app and a session nonce.
- The webhook route returns the expected URL-verification challenge.
- Anonymous community access is denied; demo login is disabled even with valid CSRF.

The user subsequently confirmed that **Connect Slack** works. Automated checks
still use mocked OAuth responses and community data; they do not complete an
installation or send Slack messages.
This remains a development deployment, subject to the existing runtime limitations
described in [the architecture notes](frontend-backend.md).

## Interface review

Home is the single policy list. **Add** and policy details use Kevin's conversational
authoring page with its original styles, embedded in the React shell. Name, description, type, and script code
remain editable for inactive drafts; Constitutional **Add** preselects that type.
Conversation, editable blocks, the overview flow, and step reviews are saved with
the policy. Start with the example while live conversation is disabled. Saving
never runs `setup` or installs a policy. Existing policies expose their code and
governed lifecycle controls under **Code & tests**. The actual-runtime scenario runner
remains under **Policy tools → Scenario tests**. See the [authoring notes](frontend-backend.md#policy-authoring).

Community document rows reopen the shared edit dialog. Members has separate
**Manage roles** and **Assign a role** dialogs. Settings lists installed integrations
as cards; **Add Integration** opens the catalog and connection form. Sign-in and
Connect share the original split layout and a common Slack button.

The current local setup enables `POLICYKIT_PREVIEW_ACTIVITY=1` in ignored
`.local/config.json`. This Slack-local setting adds four completed proposals and
four log entries labeled **Sample** to authenticated API responses. They are
read-only display fixtures: no proposals, actions, or audit logs are inserted into
the database. Set the value to `0` before the next backend start to hide them.
Production settings do not enable this feature.

Nine browser checks use mocked community/API data to exercise the layouts,
editor, document dialogs, role dialogs, and integration selection. They do not
install integrations or send Slack messages.

The coding agent now runs as the Django `coding_agent` app and a Celery worker
restricted to its own queue. Port 8001 and the former internal FastAPI service are
retired. Existing completed run history is retained by the app-move migrations;
any unfinished run from the old in-memory service must be submitted again.


For manual live authoring tests, put the Bedrock API key in ignored
`.local/authoring.env` as `AWS_BEARER_TOKEN_BEDROCK`, then run
`python3 scripts/dev.py restart-authoring`. Opening policies or loading examples
makes no model calls. Chat, field resolution, and Generate Policy Bot are triggered
by user interaction; generation submits one coding-agent run at a time.

## Resetting the database

There is no migration path from a database created before the migration squash,
nor from any database the retired staged engine created. Resetting is the normal
answer to a failed `migrate`, not a last resort, so it is one command:

```sh
.local/script-policy-dev reset --yes
.local/script-policy-dev up
```

It dumps the old database to `.local/backups/<timestamp>-pre-reset/` before
dropping it, stops the services first (a worker holding a connection makes
`dropdb` fail), recreates the database and migrates it. Without `--yes` it
prints what would be lost and exits.

Afterwards the stack is connected to nothing: open the ngrok URL, use **Connect a
community**, authorize Slack, sign in, and reinstall the ladder with
`.local/install-live-tests`. Revision ids restart at 1.

The dumps are a record, not a rollback -- the current code cannot read a schema
older than the squash. Keep the commit that could if that matters.

`up` now refuses to start when the models have changes with no migration, rather
than letting the mismatch surface later as a query error.
