Writing Policies
================

A policy is one Python script. The authoring interface saves a name, description,
kind and complete script. There are no separate execution-stage fields.

Register event handlers
-----------------------

Installation runs ``setup(ctx)`` once and persists the handlers it registers.
Only top-level function names are stored; callbacks cannot capture local closures.

.. code-block:: python

    def setup(ctx):
        ctx.on("message_posted", review_message)

    def review_message(event, ctx):
        if "spam" in event.data.get("text", "").lower():
            ctx.reject()
        else:
            ctx.approve()

``ctx.approve()`` marks the proposal passed and executes its action when needed.
``ctx.reject()`` marks it failed and reverts a reversible action. Returning without
a decision leaves the proposal pending. Scripts must arrange later work themselves;
the engine does not rerun pending handlers on a timer.

State and delayed decisions
---------------------------

``ctx.store`` persists JSON values across events and callbacks. This store is shared
by all proposals for the policy, so use per-message or per-report keys for parallel
workflows. ``ctx.on`` describes entry points, not stages of one proposal.

.. code-block:: python

    def setup(ctx):
        ctx.on("message_posted", wait_then_approve)

    def wait_then_approve(event, ctx):
        ctx.schedule(60, finish)

    def finish(ctx):
        ctx.approve()

A scheduled callback retains the originating proposal, receives serialized
arguments followed by ``ctx``, and is claimed at most once by the worker. Disabling
the policy pauses its callbacks. A callback error is recorded rather than retried
implicitly. Callbacks created by the older runtime have no proposal association.

Scopes and platform access
--------------------------

Platform, constitution and trigger policies share this runtime. Their kind and
optional action types limit which events are eligible. ``ctx.on("*", handler)``
subscribes to all eligible events; otherwise use the event name from the manifest.

The runtime exposes documented methods such as ``ctx.post_message`` and
``ctx.execute_action`` through platform adapters. The integration owns external API
calls. Old stage globals and return-status constants are not injected.

The machine-readable contract is exported by ``manage.py export_script_manifest``.
See ``docs/generated-policy-api.md`` for its schema and deployment endpoints, and
``docs/script-policies.md`` for migration details and runtime limitations.

Saving a draft does not install it. Installation may call the platform; test scripts
with the local playground before explicitly installing and enabling them.
