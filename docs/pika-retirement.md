# Pika retirement

This cleanup removes the modular authoring system described in the [Pika paper](https://arxiv.org/html/2310.04329v2), sections 3–5: custom actions, reusable procedures and decorators, and forms that compile those components into executable PolicyKit policies.

## Removed

- `CustomAction`, `FilterModule`, `Transformer`, `Procedure`, and `PolicyTemplate`, plus `Policy.policy_template`.
- The component JSON libraries, their loading helpers, the `populate_templates` command, and the `generate_codes` compiler.
- The no-code forms, the CollectiveVoice workflow authoring app, and the old policy creation/editor templates and routes.
- Unused filter-form metadata and Python-source-generating `execution_codes` methods on action classes.
- Template-copy helpers and tests for that retired workflow, including obsolete `Policy.is_template` tests.

The dashboard now opens `/main/policy/?policy=<id>` to inspect an installed policy's code. Existing `/main/editor/?policy=<id>` bookmarks also open this page. Removal and recovery still use governed constitution actions. The old Add/Edit authoring buttons are gone.

## Retained

`BasePolicy`, the staged `Policy` executor, `GeneratedPolicy`, proposals, votes, platform actions, integrations, and onboarding starter kits remain. `PolicyVariable` is still consumed by the staged policy engine. `EXECUTE_PARAMETERS` and `EXECUTE_VARIABLES` remain because script execution and manifest generation consume them.

Generated policies can still be deployed through `/api/generated_policies/deploy`; their context endpoint and `export_script_manifest` command remain. The existing `policy_action_save` endpoint and constitution actions still support executable staged policies. This change does not introduce a replacement authoring UI or address separate script-runtime design issues.

## Database migration

`policyengine.0029_remove_pika_authoring` removes the five authoring models, their relationships, and the link from `Policy` to its authoring template. Existing compiled policy rows, code blocks, variables, action types, and script runtime records remain.

Applying this migration deletes saved Pika authoring configurations. Back up the database before upgrading any existing installation. Reversing the migration recreates the old schema but cannot recover those configurations; recovering their data requires the backup. Historical migrations are retained so fresh installations and upgrades follow the same migration chain.

## Validation

The cleanup regression tests are:

```sh
python manage.py test tests.test_policy_detail tests.test_pika_migration
```

They cover authenticated community-scoped inspection, escaped code display without execution, retired routes, governed policy removal/recovery, and an upgrade containing saved authoring components, compiled policies, and script state. Run these against a disposable PostgreSQL test database; the preceding `0028_basepolicy` migration uses PostgreSQL-specific SQL.

Validation on this branch: 70 focused regression tests pass, including the existing engine, policy-save, utility, script-runtime, and community-creation tests. Fresh database migrations, Django system checks, migration checks for the changed apps, and the frontend production build also pass.

Broader checks reproduce these existing issues at the unmodified `2cf522b8` baseline:

- Seven API test failures: dashboard tests expect a `proposals` key, and member tests expect a list response rather than the current response object.
- The starter-kit initialization test raises `KeyError: 'roles'`.
- The all-app migration check reports a missing `SlackAdvancedVote` proxy migration in the installed external Metagov package. There is no migration drift in the changed PolicyKit apps.
