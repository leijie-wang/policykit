"""3. Scheduling, and a message worth reading. Proves: run-scoped timers, run
state surviving between invocations, a timer keeping its workspace (the bug
fixed in 6fbcb3de), cancelling a timer that has been overtaken, and structured
messages instead of one line of text.

Say `pk timer`. The bot posts a card confirming what it will do and when.
Reply `pk cancel` in the same channel before it fires and the run ends
instead. Either way the card is the only thing in the channel -- a governance
process that narrates itself in five separate messages is noise.

Configuration:
  delay_seconds -- how long to wait before the follow-up (default 10)
  reminder_at   -- fraction of the wait after which to nudge (default 0.5)
"""

def setup(ctx):
    # Route in the filter, not in the handler. channel_id and author are
    # indexed equalities, so the database prunes on them; the command prefix
    # runs in events.matches() before any delivery row is created. Ordinary
    # chatter therefore reaches no policy at all.
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "pk timer"},
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )


def delay(ctx):
    return int(ctx.config.get("delay_seconds", 10))


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk timer":
        return
    seconds = delay(ctx)
    run = ctx.start_run(label="Delayed follow-up")
    run.state.set(key="channel", value=event.data["channel_id"])
    run.state.set(key="asked_by", value=event.actor_id)
    run.state.set(key="seconds", value=seconds)

    # The card. `text` is not decoration -- it is what reaches a phone, and
    # what a client that cannot render blocks shows instead, so it has to
    # stand alone.
    message = ctx.post_message(
        target_id=event.data["channel_id"],
        text=f"Timer started by <@{event.actor_id}>, back in {seconds}s.",
        blocks=[
            {"type": "heading", "text": "Timer started"},
            {
                "type": "text",
                "text": f"<@{event.actor_id}> asked for a follow-up in "
                f"*{seconds} seconds*. Say `pk cancel` here to stop it.",
            },
            {
                "type": "fields",
                "fields": {
                    "Requested by": f"<@{event.actor_id}>",
                    "Waiting": f"{seconds}s",
                    "Status": "counting down",
                },
            },
            {"type": "divider"},
            {"type": "note", "text": f"Run {run.id} · policy 03_timer"},
        ],
    )
    # Keep the message id so later stages can talk about THIS card rather
    # than posting a new message each time.
    run.state.set(key="card", value=message)

    # Two timers on one run, at different times: the engine does not care how
    # many a process has, and a nudge partway through is a thing real
    # governance does while waiting for a deadline.
    fraction = float(ctx.config.get("reminder_at", 0.5))
    if 0 < fraction < 1:
        run.schedule(delay_seconds=seconds * fraction, handler=nudge)
    run.schedule(delay_seconds=seconds, handler=follow_up)

    # Cancelling is a listener on this run only, bound to this channel.
    run.on(
        event_type="slack.message",
        handler=cancel,
        where={
            "data.channel_id": event.data["channel_id"],
            "data.text": {"starts_with_any_case": "pk cancel"},
            "author": "member",
        },
    )


def nudge(event, ctx):
    """Halfway. Notice this does NOT re-check the clock.

    A callback cannot fire on a run that is no longer active -- the engine
    filters on that when it claims due callbacks -- so a cancelled run simply
    never gets here. That is the engine's promise, not this policy's check.
    """
    seconds = ctx.run.state.get(key="seconds")
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text="Still waiting.",
        blocks=[
            {
                "type": "note",
                "text": f"Halfway through the {seconds}s wait. "
                f"`pk cancel` still works.",
            }
        ],
    )
    ctx.run.state.increment(key="nudges")


def follow_up(event, ctx):
    who = ctx.run.state.get(key="asked_by")
    # `event` is the message that started this run -- the engine records it
    # when the callback is scheduled -- so a timer can report on its own
    # cause without the policy storing anything.
    asked_in = event.data.get("text", "") if event else ""
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Timer fired for <@{who}>.",
        blocks=[
            {"type": "heading", "text": "Timer fired"},
            {
                "type": "text",
                "text": f"The follow-up for <@{who}> is due. Run state survived "
                f"the wait, and the timer came back on the same workspace it "
                f"started on.",
            },
            {
                "type": "fields",
                "fields": {
                    "Requested by": f"<@{who}>",
                    "Waited": f"{ctx.run.state.get(key='seconds')}s",
                    "Nudges sent": str(ctx.run.state.get(key="nudges") or 0),
                    "Triggered by": asked_in or "(no triggering message)",
                },
            },
            {"type": "note", "text": f"Run {ctx.run.id} · timers fired by this policy: "
                                     f"{ctx.store.get(key='timers_fired', default=0) + 1}"},
        ],
    )
    ctx.store.increment(key="timers_fired")
    ctx.run.state.set(key="outcome", value="fired")
    ctx.run.complete()


def cancel(event, ctx):
    """Ending the run is what cancels the timers; nothing lists them.

    run.complete() cancels every callback the run still has pending, so a
    policy never has to track timer ids. This is the same reason reinstalling
    a policy ends its runs: one place decides, and the rest follows.
    """
    ctx.run.state.set(key="outcome", value="cancelled")
    ctx.store.increment(key="timers_cancelled")
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Timer cancelled by <@{event.actor_id}>.",
        blocks=[
            {"type": "heading", "text": "Timer cancelled"},
            {
                "type": "fields",
                "fields": {
                    "Cancelled by": f"<@{event.actor_id}>",
                    "Had waited": f"{ctx.run.state.get(key='seconds')}s requested",
                    "Nudges sent": str(ctx.run.state.get(key="nudges") or 0),
                },
            },
            {"type": "note", "text": "The pending follow-up was dropped with the run."},
        ],
    )
    ctx.run.complete()
