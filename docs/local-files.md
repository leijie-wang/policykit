# Local files and retired development folders

The application runs from `frontend/` and `policykit/`. Documentation is under
`docs/`; `scripts/` and `docker/` own local service/build tooling.

The main `repos/policykit` folder checks out `refactor/script-policy-only` and,
since December 6, is also what the Slack-connected stack runs.
`.local/worktrees/script-policy` is a detached snapshot kept only for reference;
nothing runs from it. See "Which checkout serves Slack" in `slack-local.md`.

| Path | Keep or remove? |
| --- | --- |
| `.local/` | Keep. Native Python environment, databases, process state, collected Django admin assets, backups, and backend configuration. |
| `.env` | Keep private. Existing local Slack/ngrok configuration. |
| `frontend/node_modules/` | Keep for local builds and browser checks. It is reproducible with `npm ci`. |
| `frontend/dist/` | Keep while the local preview server is running; it serves these built files. |
| `.claude/` | Private local coding-tool settings, not application code. Not needed by Django; preserved as user configuration. |
| `policykit/templates/` | Retained standalone error templates; React owns the product pages. Django supplies its admin templates. |
| `policykit/celerybeat-schedule` | Active scheduler state; do not remove during cleanup. |
| `../pk-sandbox/` | Reference checkout only. The app now generates and tests using its own runtime; this checkout is not required. |
| `../policy-llm/` | Upstream reference for the retained authoring UI; not a separate running service. |

On November 15, 2026, the workspace cleanup removed the unused old `.venv/`, two
obsolete Metagov source copies (`metagov/` and `policykit/src/`), the ignored
`policykit/deprecated.py` scratch file, a historical root log, and stale browser
results/bytecode. Since November 19 the application imports the checked-in source
under `vendor/metagov`; native setup and Docker both use that local gateway.

The sibling `policykit-deliberation/` was an unversioned Python/notebook prototype:
it suggested three governance alternatives, then summarized a policy against
Pika's former action/procedure templates. It had no browser frontend and no imports
from the current application. It was removed from the active workspace, along
with its unused environment. Unique source, notebook, and private configuration
were archived locally before deletion; no credentials are in Git.

Recovery copies are in the outer workspace's
`.workspace-backups/2026-11-15-docs-cleanup/`. Archives were verified against their
source before removal. Old environment dependency versions are recorded there;
installed packages and interpreter caches are not archived.

Legacy Bootstrap, CodeMirror, jQuery, Pika templates, and the backend Node build
were already removed in earlier restructuring commits. Existing governance
proposal/datastore/ballot table mappings now live in `policyengine/history/models.py`
for read-only archive inspection. Their execution helpers, integration vote
receivers and dashboard lists have been removed. Current voting records live in
`policyengine/features/models.py`. Discord WIP remains in its separate Git stash.
