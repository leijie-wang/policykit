"""3. Scheduling. Proves: run-scoped timer, run state surviving between
invocations, and that a timer keeps its workspace (the bug fixed in 6fbcb3de).

Say `pk timer`. The bot confirms, then follows up after `delay_seconds`.

Configuration:
  delay_seconds -- how long to wait before the follow-up (default 10)
"""

def setup(ctx):
    # Route in the filter, not in the handler. The channel is an indexed
    # equality, so the database prunes on it; the command prefix and the
    # bot_id check run in events.matches() before any delivery row is
    # created. Ordinary chatter therefore reaches no policy at all.
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.channel_id": "__CHANNEL__",
            "data.text": {"iprefix": "pk timer"},
            "data.bot_id": {"exists": False},
            "actor_id": {"not": ""},
        },
    )


def delay(ctx):
    return int(ctx.config.get("delay_seconds", 10))


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk timer":
        return
    seconds = delay(ctx)
    run = ctx.runs.start(label="Delayed follow-up")
    run.state.set(key="channel", value=event.data["channel_id"])
    run.state.set(key="asked_by", value=event.actor_id)
    ctx.post_message(
        target_id=event.data["channel_id"],
        text=f"Timer started. Back in {seconds}s.",
    )
    run.schedule(delay_seconds=seconds, handler=follow_up)


def follow_up(event, ctx):
    channel = ctx.run.state.get(key="channel")
    who = ctx.run.state.get(key="asked_by")
    ctx.post_message(
        target_id=channel,
        text=f"Timer fired for <@{who}>. Run state survived.",
    )
    ctx.store.increment(key="timers_fired")
    ctx.run.complete()
