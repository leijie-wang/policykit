"""2. Voting, completable by one person. Proves: vote feature, Slack
interactivity webhook, vote.changed delivery, run lifecycle.

Say `pk vote`. Click one button. One ballot is enough to close it.
"""

def setup(ctx):
    ctx.on("slack.message", start, where={"data.channel_id": "__CHANNEL__"})


def start(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
    if event.data.get("text", "").strip().lower() != "pk vote":
        return
    run = ctx.runs.start("Single-voter decision")
    run.state.set("channel", event.data["channel_id"])
    vote = run.votes.open(
        event.data["channel_id"], "Adopt the proposal?", ["yes", "no"]
    )
    vote.on(changed)


def changed(event, ctx):
    vote = ctx.votes.get(event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < 1:
        return
    vote.close()
    winner = sorted(counts, key=lambda option: -counts[option])[0]
    ctx.run.state.set("outcome", winner)
    ctx.post_message(
        ctx.run.state.get("channel"), f"Vote closed. Result: {winner} ({counts})"
    )
    ctx.store.increment("votes_completed")
    ctx.run.complete()
