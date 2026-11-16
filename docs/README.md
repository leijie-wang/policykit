# PolicyKit documentation

Application Markdown documentation lives directly in this folder. The repository
root keeps only its project README and license. The existing Sphinx documentation
remains under `source/`, with its build assets beside it.

| Document | Purpose |
| --- | --- |
| [script-policies.md](script-policies.md) | Single-script policy model, event runtime, migration and validation. |
| [frontend-backend.md](frontend-backend.md) | Architecture, local startup, Docker, samples, and service boundaries. |
| [slack-local.md](slack-local.md) | Local Slack connection and ngrok setup. |
| [frontend.md](frontend.md) | Frontend development, shared components, and asset ownership. |
| [policy-authoring-frontend.md](policy-authoring-frontend.md) | Kevin's original authoring UI, provenance, persistence, and React integration. |
| [policy-authoring-backend.md](policy-authoring-backend.md) | Authenticated authoring APIs and backend model configuration. |
| [coding-agent.md](coding-agent.md) | Generation/testing app, worker, and temporary Brian pipeline adapter. |
| [generated-policy-api.md](generated-policy-api.md) | Script manifest, deployment context, and external deployment API. |
| [integrations.md](integrations.md) | Community-platform integration responsibilities. |
| [pika-retirement.md](pika-retirement.md) | Removed Pika authoring code and historical migration. |
| [local-files.md](local-files.md) | Active local directories and retired development leftovers. |

The [Sphinx index](source/index.rst) covers the script policy engine and its
APIs. Its installation material predates the frontend/backend restructuring;
use the current local setup guides above for this branch.
