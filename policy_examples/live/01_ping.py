"""1. Trigger-action. Proves: inbound event -> handler -> outbound Slack action.

Say `pk ping` in the channel. The bot replies and counts.
"""

def setup(ctx):
    # Route in the filter, not in the handler. The channel is an indexed
    # equality, so the database prunes on it; the command prefix and the
    # bot_id check run in events.matches() before any delivery row is
    # created. Ordinary chatter therefore reaches no policy at all.
    ctx.on(
        event_type="slack.message",
        handler=ping,
        where={
            "data.channel_id": "__CHANNEL__",
            "data.text": {"iprefix": "pk ping"},
            "data.bot_id": {"exists": False},
            "actor_id": {"not": ""},
        },
    )


def ping(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk ping":
        return
    count = ctx.store.increment(key="pings")
    ctx.post_message(target_id=event.data["channel_id"], text=f"pong ({count})")
