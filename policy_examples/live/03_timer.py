"""3. Scheduling. Proves: run-scoped timer, run state surviving between
invocations, and that a timer keeps its workspace (the bug fixed in 6fbcb3de).

Say `pk timer`. The bot confirms, then follows up after `delay_seconds`.

Configuration:
  delay_seconds -- how long to wait before the follow-up (default 10)
"""

def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={"data.channel_id": "__CHANNEL__"},
    )


def delay(ctx):
    return int(ctx.config.get("delay_seconds", 10))


def start(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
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
    run.schedule(delay_seconds=seconds, func=follow_up)


def follow_up(ctx):
    channel = ctx.run.state.get(key="channel")
    who = ctx.run.state.get(key="asked_by")
    ctx.post_message(
        target_id=channel,
        text=f"Timer fired for <@{who}>. Run state survived.",
    )
    ctx.store.increment(key="timers_fired")
    ctx.run.complete()
