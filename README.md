# PolicyKit

Consider the platforms we use for online communities today. These platforms only offer governance options that are top-down, autocratic, and punitive, involving admins and mods. But what if platforms could provide other types of governance, such as more democratic ones? What if communities could <i>build for themselves</i> the governance that suits their needs and values?  

PolicyKit is a governance-authoring application built with [PolicyKit](https://policykit.org/) that leverages [Metagov Gateway's](https://gateway.metagov.org/) open-source API gateway.

PolicyKit currently supports governance-authoring on Slack, Reddit, and Discourse through custom-coded policies for each platform. See the [PolicKit documentation](https://policykit.readthedocs.io/en/latest/writing_policies.html) for more information on how to write a policy, and the Metagov [Gateway documentation](https://docs.metagov.org/en/latest/driver_tutorial.html) on how to extend those policies using the Gateway plugins. Discord support is in development.

See the [documentation index](docs/README.md) for development, authoring, integrations, and local-file guidance.

## Installing and Developing PolicyKit

This branch has a standalone React frontend, a Django API backend with a `coding_agent` app for script generation and testing. Start the local playground with:

```sh
python3 scripts/dev.py setup
python3 scripts/dev.py up
```

Open **http://localhost:5173** and choose **Open local playground**. See [frontend/backend architecture and setup](docs/frontend-backend.md) for prerequisites, sample policies, service controls, and optional backend generation configuration. The published installation guide predates this separation.

For real Slack login through ngrok, see [Slack local testing](docs/slack-local.md) and start with `python3 scripts/dev.py up --profile slack`.

For the container playground, run
`POLICYKIT_HTTP_PORT=5174 docker compose -p policykit-refactored up --build -d --wait`
and open **http://localhost:5174**. This uses separate container data and leaves
the native Slack setup on port 5173 available. See the
[container setup](docs/frontend-backend.md#container-alternative).

Policies now use one complete script and a single `Policy` model. Kevin’s authoring UI now connects to code generation, actual-runtime scenario tests, and explicit installation in Slack. No adjacent sandbox checkout is required. See [the coding-agent workflow](docs/coding-agent.md). The staged execution engine has been removed; see [script policies and upgrading](docs/script-policies.md) before migrating an existing database.

The Pika form-based authoring system has been retired. See [Pika retirement](docs/pika-retirement.md) for the removal scope, migration behavior, and retained policy execution APIs.

Product pages, styles, and assets live in `frontend/`. Django keeps only its admin
utilities and standalone error templates. Legacy Bootstrap, CodeMirror, jQuery,
template previews, and the backend JavaScript build have been removed. Generated
admin assets go in ignored `.local/django-static/`; see the
[asset layout](docs/frontend-backend.md#assets-and-templates).

## Learn More

You can learn more about PolicyKit and its origins in Elinor Ostrom's framework of commons governance in the PolicyKit team's ACM UIST 2020 [paper](https://policykit.org/static/policyengine/pdf/policykit_uist2020.pdf) and [video](https://vimeo.com/446531759).

The script runtime architecture and migration behavior are described in [docs/runtime-architecture.md](docs/runtime-architecture.md).
