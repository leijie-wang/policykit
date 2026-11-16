# Script policies

`Policy` is the only executable policy model. It owns a complete Python
`script_code`, name, description, community, kind, action scope, installation
status, and registered handlers. There are no policy subclasses or executable
filter/initialize/check/notify/success/fail fields.

## Runtime

1. Save a draft through the React authoring page. Saving does not execute code.
2. Install explicitly with `install_script_policy` (the deployment API and
   governed policy changes call it). It runs `setup(ctx)` and persists the
   handlers registered with `ctx.on(event_name, handler)`. Installation does
   not itself enable a disabled draft; activation is a separate governed action.
3. An integration creates an action. Permissions are checked by the existing
   action layer. `engine.evaluate_action` selects active, installed policies
   whose kind/action scope and registered event match.
4. Each matching policy gets a proposal. The dispatcher claims and delivers
   its initial event once. A handler may call `ctx.approve()` or `ctx.reject()`;
   returning without either leaves the decision pending.
5. Later work must be explicit: `ctx.schedule(seconds, function, *arguments)`
   stores a named callback, its JSON arguments, and its originating proposal.
   Celery fires it once, with `ctx` as the last argument. It can schedule another
   callback or decide the original proposal. The old periodic stage checker is
   gone. Disabling a policy pauses its outstanding callbacks.

`ctx.store` is persistent **policy-wide** state; key it by report/message ID when
several workflows are active. `handler_registry` describes entry points, not
workflow progress. Registrations made outside installation are not persisted.
`ctx.on("*", handler)` receives any eligible event in the policy's action scope.
The policy kinds (platform, constitution, trigger) remain governance categories;
they all execute through the same dispatcher.

`SlackPlatformAdapter` belongs to `integrations/slack/`. Platform authentication,
webhooks, and API calls remain there. Scripts use the runtime's documented
platform methods. The old injected stage globals (`slack`, `metagov`, `proposal`,
`PASSED`, etc.) are not part of the script API. See
[the manifest and API](generated-policy-api.md) for the supported capabilities.
Integration event delivery remains available, but old stage examples using
Metagov governance-process globals require explicit adapter work before reuse.

Multiple subscribed policies run independently; this refactor does not define
a new conflict-resolution rule between their decisions. RestrictedPython remains
the existing language guard, not process isolation or a CPU timeout. Test scripts
in the local playground before installing them in a connected community.

## Upgrade from the two-model runtime

The migration sequence is `policyengine.0030`, `constitution.0008`,
`webapi.0004`, then `policyengine.0031`.

- Existing script policies keep their primary keys, code, enabled/installed
  state, handlers, stores, scheduled callbacks, proposal links, and authoring
  state. Existing callback rows have no proposal association because the old
  schema did not record one; the migration does not guess it.
- Old staged policies become inactive, uninstalled drafts with the same IDs,
  names, descriptions, kind and action scope. Their complete old source,
  variables, bundled-policy links, and pending proposal IDs are copied to
  `PolicyMigrationArchive`. The archive is data only and cannot execute.
- Pending staged proposals and staged policy-edit proposals become `cancelled`
  with an explanation. Completed proposal history stays intact. Existing events
  are marked delivered so the migration never replays them.
- `BasePolicy`, `GeneratedPolicy`, old stage columns, and `PolicyVariable` tables
  are removed, along with the unused action-bundling flag. Historical migration
  files remain necessary for upgrades.
- Basic testing/dictator/moderator starter kits now install complete scripts.
  Disabled democracy/jury templates and the old onboarding voting example were
  removed rather than translated into unreviewed governance behavior.

Back up the database and test this upgrade against a copy before applying it to
an existing installation. Pause policy workers during the migration and start
workers from the new checkout afterward; old workers refer to removed tables
and tasks. These source-archiving migrations are intentionally irreversible:
rollback means restoring the old code **and** the database backup.

An existing community needs reviewed script replacements for its staged rules,
including constitutional rules. Rewriting and enabling those rules is an
explicit follow-up; the migration does not invent equivalent scripts. To inspect
one archived source in a Django shell:

```python
from policyengine.models import PolicyMigrationArchive
archive = PolicyMigrationArchive.objects.get(
    source_model="policyengine.Policy", source_pk=POLICY_ID,
)
archive.data["policy"]
```

The refactor was developed in a separate worktree on `refactor/script-policy-only`.
The original local Slack instance and its database were not migrated.

## Validation

Run against an isolated PostgreSQL database with model generation disabled:

```sh
python manage.py test tests webapi coding_agent
python manage.py makemigrations policyengine constitution webapi --check --dry-run
python manage.py export_script_manifest
cd ../frontend && npm run build
```

`tests.test_policy_migration` creates its own disposable PostgreSQL database and
migrates populated historical data forward. It covers Pika table retirement,
policy replacement, pending decisions, script stores/callbacks, authoring drafts,
and coding-agent history. The test DB user needs database-creation privileges.
The external installed Metagov package has a pre-existing proxy-model migration
mismatch; the owned-app migration check above isolates PolicyKit's changes.

Verified on this branch: 106 backend tests, including the populated forward
migration, and 14 browser tests pass. The React production build and owned-app
migration consistency check pass. No live model calls or Slack mutations were
used. The Sphinx HTML build was not run; its optional dependencies are not present
in the local test environment.
