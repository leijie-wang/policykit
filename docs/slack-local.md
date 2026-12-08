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

## Which checkout serves Slack

`.local/script-policy-dev` runs **`repos/policykit`**, the main checkout. Verify
after any restart:

```sh
lsof -a -p "$(pgrep -f 'manage.py runserver')" -d cwd -Fn
```

This is worth checking because getting it wrong produces false results rather
than errors. The launcher once ran the detached worktree
`.local/worktrees/script-policy`, which had fallen five commits behind: an edit in
the main folder passed the test suite, passed rehearsal and passed any check run
from a shell there, while the webserver handling real Slack events ran different
code. One Slack vote fix was "verified" that way and was still broken in the
workspace -- the same `pk vote` failed as delivery #47 and succeeded as #52 once
the launcher was switched, with no code change in between.

The worktree is kept only for reference and nothing runs from it.
`POLICYKIT_LOCAL_DIR` pins the shared `.local`, so the database, Redis queue,
virtual environment and credentials are the same either way.

The same hazard applies to the running *processes*, not just the folder: a Celery
worker holds the engine code it started with, so restart before reinstalling
policies. `install-live-tests` checks this and refuses.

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
