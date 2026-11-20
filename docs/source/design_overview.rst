Design Overview
===============

PolicyKit runs complete event-driven scripts. The script owns governance logic;
the engine owns delivery, scoped state, permissions, scheduling and execution status.

Data model
----------

* A ``Community`` groups platform connections, roles, documents and policies.
* ``Policy`` has platform or constitution scope. Triggering is a subscription,
  not a third policy category. ``PolicyRevision`` pins installed code,
  configuration and capability grants.
* A script explicitly creates a ``PolicyRun`` for a workflow. Events that are
  ignored or only update policy-wide state need not create runs.
* ``StateEntry`` stores JSON with a policy owner and optional run owner. Scripts
  cannot query completed runs; they deliberately curate their policy-wide data.
* ``EventSubscription`` associates an event type, preliminary conditions and a
  top-level handler with a revision and optionally a run. ``EventDelivery``
  records one occurrence. ``ScheduledCallback`` stores explicit delayed work.
* ``Vote`` and ``Ballot`` provide optional voting storage. A run may contain many
  votes; the script defines thresholds, winners and other domain outcomes.
* ``ActionRequest`` records an operation awaiting an explicitly assigned policy's
  decision. It is separate from a run's active/completed/error lifecycle.
* Old ``Proposal`` and ballot tables are historical records, not the execution API.

Module boundaries
-----------------

The React frontend hosts Kevin's authoring interface. Django's coding-agent app
generates and tests scripts against the same runtime used after installation,
with fake platform transport. Installing tested code is a separate user action.

Metagov handles platform authentication, API transport and verified incoming
events. PolicyKit integrations normalize these events and implement platform
features. Shared voting semantics live in ``policyengine/features/voting.py``;
Slack presentation and interaction handling live in ``integrations/slack/voting.py``.
There is no requirement that every integration implement every feature.

The engine matches policy/run subscriptions before executing handlers. Complex
conditions remain in the script. Multiple runs may match the same occurrence.
Voting events are private to the owning policy. Completing a run removes its
listeners and cancels its timers; approval/rejection is a separate script decision.

Migration and limits
--------------------

Existing installations become inactive drafts with metadata archived; old pending
callbacks/proposals are cancelled. Migrations do not run scripts or call platforms.
Inspect and reinstall scripts explicitly before reconnecting live execution.

Live handlers are synchronous and use RestrictedPython, not a process sandbox.
Platform effects are not transactional with database writes. There is no automatic
Python-stack recovery or replay of failed effects. See ``docs/runtime-architecture.md``
and ``docs/script-policies.md`` for the current contract and review decisions.
