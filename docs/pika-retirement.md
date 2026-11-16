# Pika retirement

This cleanup removes the modular authoring system described in the [Pika paper](https://arxiv.org/html/2310.04329v2), sections 3–5: custom actions, reusable procedures and decorators, and forms that compile those components into executable PolicyKit policies.

## Removed

- `CustomAction`, `FilterModule`, `Transformer`, `Procedure`, and `PolicyTemplate`, plus `Policy.policy_template`.
- The component JSON libraries, their loading helpers, the `populate_templates` command, and the `generate_codes` compiler.
- The no-code forms, the CollectiveVoice workflow authoring app, and the old policy creation/editor templates and routes.
- Unused filter-form metadata and Python-source-generating `execution_codes` methods on action classes.
- Template-copy helpers and tests for that retired workflow, including obsolete `Policy.is_template` tests.

## Current authoring and runtime

React owns policy authoring. Its Add and detail pages use Kevin's authoring
interface, backed by Django APIs. All executable policies now use the single
`Policy` script model; see [script policies](script-policies.md) for the subsequent
removal of staged execution, variables, autocomplete, and the stage-save endpoint.
`EXECUTE_PARAMETERS` and `EXECUTE_VARIABLES` describe platform action capabilities
and remain in use by script execution and manifest generation.

## Historical migration

`policyengine.0029_remove_pika_authoring` removes the five authoring models and
their relationships. It deletes saved Pika authoring configurations. Recovering
those configurations requires a database backup; reversing the schema migration
cannot recover their data. Subsequent script-policy migrations preserve the old
compiled policy source in a non-executable archive before dropping stage columns.
Historical migration files remain so fresh installs and upgrades follow the same
migration chain.

`tests.test_policy_migration` tests the combined forward upgrade in a disposable
PostgreSQL database, including saved Pika components, compiled policies, script
state, authoring drafts and coding-agent history.
