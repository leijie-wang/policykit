"""1. Trigger-action. Proves: inbound event -> handler -> outbound Slack action.

Say `pk ping` in the channel. The bot replies and counts.
"""

def setup(ctx):
    ctx.on("slack.message", ping, where={"data.channel_id": "__CHANNEL__"})


def ping(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
    if event.data.get("text", "").strip().lower() != "pk ping":
        return
    count = ctx.store.increment("pings")
    ctx.post_message(event.data["channel_id"], f"pong ({count})")
