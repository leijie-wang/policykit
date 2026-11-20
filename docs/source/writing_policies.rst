Writing Policies
================

A policy is one Python script with platform or constitution scope, configuration
and granted capabilities. The runtime contract is ``policykit-script-v2``.

Register handlers and start workflows
------------------------------------

Installation runs ``setup(ctx)`` transactionally to register entry listeners and
initialize state. It cannot send messages or perform other external effects.
Handlers and callbacks must be top-level functions, not closures.

.. code-block:: python

    def setup(ctx):
        ctx.on("slack.message", begin, where={"data.channel_id": "C_REPORTS"})

    def begin(event, ctx):
        if not event.data.get("text", "").startswith("report:"):
            return
        run = ctx.runs.start("Report review")
        run.state.set("report", event.data["text"])
        run.on("slack.message", reply,
               where={"data.thread_id": event.data["message_id"]})
        run.schedule(3600, remind)
        ctx.store.increment("reports_received")

    def reply(event, ctx):
        if event.data.get("text") == "resolved":
            ctx.run.state.set("outcome", "resolved")
            ctx.run.complete()

    def remind(ctx):
        ctx.log("Report is still open")

Use actual connected channel IDs. Preliminary ``where`` filters compare scalars
or ``{"in": [...]}`` on event fields; complex validation remains in the handler.
A policy listener can start a run. A run listener receives that run as ``ctx.run``.
Identical registrations are idempotent within one owner; multiple runs can listen
to the same event. No workflow is implicitly created for an ignored occurrence.

State and scheduling
--------------------

``ctx.store`` is policy-wide. ``run.state`` uses the same JSON key/value API for
one run. ``ctx.config`` is read-only configuration pinned to the installed revision.
Use ``increment`` for atomic counters. State access is capability-scoped; scripts
cannot access another policy or query historical runs. A stored run ID can reopen
an owned unfinished run through ``ctx.runs.get(id)``.

``run.schedule(seconds, callback, *args)`` persists a callback with the same run
and revision. It receives saved arguments and ``ctx`` last. A script can schedule
another callback to poll, or listen for events instead. Pausing retains listeners
and timers; completing or cancelling removes/cancels them. Failures are recorded
without silently retrying external effects. Local Python variables are not resumed
between handlers; persist necessary values explicitly.

Features and governance requests
-------------------------------

``run.votes.open(channel, title, options)`` creates an independent vote. Its
``on(handler)`` subscribes to updates with the run bound. Use ``ctx.votes.get(id)``
to read counts/ballots or close a poll. Several polls can coexist in one run;
the script decides eligibility, thresholds, ties and outcomes.

``ctx.request`` exists only when this policy is the assigned authority for a
requested action. ``approve`` executes that request; ``reject`` declines it.
Neither operation completes a run, and neither applies to ordinary observed
messages. Moderating existing content requires an explicit platform action grant.

The integration owns API calls. Scripts receive documented helpers such as
``ctx.post_message`` and ``ctx.execute_action``, not ORM objects or credentials.
The manifest is exported by ``manage.py export_script_manifest``. See
``docs/script-policies.md`` for the full example and migration notes, and
``docs/generated-policy-api.md`` for testing and explicit installation.
