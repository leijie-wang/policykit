# Local files and retired development folders

The application runs from `frontend/` and `policykit/`. Documentation is under
`docs/`; `scripts/` and `docker/` own local service/build tooling.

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
results/bytecode. The active environment imports Metagov from
`.local/venv/lib/python3.11/site-packages`, installed from the pinned dependency
in `requirements-local.txt`.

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
models, migrations, and integration modules remain because they still provide
runtime behavior or historical database compatibility. Discord WIP remains in
its separate Git stash.
