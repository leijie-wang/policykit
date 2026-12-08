# PolicyKit documentation

Each file below documents how something works now. Records of what changed and
when are git's job, not a document's -- if one of these reads like a changelog,
it has drifted and should be rewritten or deleted.

Read in this order if you are new:

| Document | Purpose |
| --- | --- |
| [engine-overview.md](engine-overview.md) | **Start here.** What a policy is, what runs it, and where to look next. |
| [script-policies.md](script-policies.md) | The authoring API in full: events, filters, state, votes, timers, limits. |
| [runtime-architecture.md](runtime-architecture.md) | Why the boundaries are where they are, and what the engine deliberately does not do. |
| [slack-local.md](slack-local.md) | Deploying against a real Slack workspace, start to finish. |

Then, by area:

| Document | Purpose |
| --- | --- |
| [frontend-backend.md](frontend-backend.md) | Service boundaries, local startup, Docker, and what belongs where. |
| [frontend.md](frontend.md) | Frontend development, shared components, and asset ownership. |
| [policy-authoring-frontend.md](policy-authoring-frontend.md) | Kevin's authoring UI: provenance, persistence, and the React boundary. |
| [policy-authoring-backend.md](policy-authoring-backend.md) | Authenticated authoring APIs and backend model configuration. |
| [coding-agent.md](coding-agent.md) | Generation and scenario testing against the actual runtime. |
| [generated-policy-api.md](generated-policy-api.md) | Script manifest and authenticated tested-artifact installation. |
| [integrations.md](integrations.md) | What an integration owes the engine, and what a feature provider implements. |

[known-issues.md](known-issues.md) lists open problems that are understood but
not fixed -- read it before building on an area it names.

`policykit/policyengine/README.md` maps that package file by file.

The [Sphinx index](source/index.rst) covers the script policy engine and its
APIs. Its installation material predates the frontend/backend restructuring; use
the setup guides above for this branch.
