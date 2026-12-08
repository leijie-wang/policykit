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

The migrations that removed the Pika models, and the ones that archived staged
policy source before dropping its columns, have been squashed away along with the
rest of the chain. The authoring models are simply absent from `0001_initial`,
and there is no forward path from a database that still has them.
