"""1. Trigger-action. Proves: inbound event -> handler -> outbound Slack action.

Say `pk ping` in the channel. The bot replies and counts.
"""

def setup(ctx):
    # Route in the filter, not in the handler. channel_id and author are
    # indexed equalities, so the database prunes on them; the command prefix
    # runs in events.matches() before any delivery row is created. Ordinary
    # chatter therefore reaches no policy at all.
    ctx.on(
        event_type="slack.message",
        handler=ping,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "pk ping"},
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )


def ping(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk ping":
        return
    count = ctx.store.increment(key="pings")
    ctx.post_message(target_id=event.data["channel_id"], text=f"pong ({count})")
