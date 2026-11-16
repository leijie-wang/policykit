Design Overview
===============

Data model
----------

* A ``Community`` groups platform communities, roles, documents and policies.
* Each platform community owns its connection and platform actions. A
  ``ConstitutionCommunity`` represents changes to PolicyKit's policies and roles.
* ``Policy`` stores one complete script and its installed event registrations.
  Platform, constitution and trigger are scopes of the same model and runtime.
* A ``Proposal`` records one policy's decision on an action. Its initial event is
  delivered once; explicit callbacks support delayed decisions.
* ``PolicyStoreEntry`` stores policy-wide workflow data. ``ScheduledCallback``
  stores a function name, JSON arguments, due time and optional proposal link.
* ``CommunityRole`` spans platforms and controls who can propose or directly
  execute governable actions.

Event flow
----------

The integration creates an action. After permission checks, the engine finds
installed subscriptions and creates a proposal for each matching policy. It
converts the action to an event and calls the registered function with
``(event, ctx)``. The script controls its logic, state, notifications and decision.

``ctx.approve()`` and ``ctx.reject()`` settle the proposal. ``ctx.schedule`` creates
explicit later work, dispatched by Celery. There is no implicit periodic
re-evaluation of a pending proposal and no second stage-based engine.

The React frontend owns authoring and presentation. Django owns policy persistence,
event delivery, platform adapters, and the coding-agent app. The coding agent
produces and tests complete scripts; installation remains a separate action.

Migration
---------

Existing script policies retain IDs and state. Staged policies become inactive
drafts with their source preserved in a non-executable archive. Historical
proposals retain their links; pending staged work is cancelled explicitly.
See ``docs/script-policies.md`` before upgrading an existing database.
