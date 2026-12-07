"""5. Timers and events combined. Proves the principle that the script
chooses its own mechanism: this vote closes on a deadline OR on reaching
a threshold, whichever happens first.

Say `pk deadline`. Either click a button, or wait ~90s.
"""

def setup(ctx):
    ctx.on("slack.message", start, where={"data.channel_id": "__CHANNEL__"})


def start(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
    if event.data.get("text", "").strip().lower() != "pk deadline":
        return
    run = ctx.runs.start("Vote with a deadline")
    run.state.set("channel", event.data["channel_id"])
    vote = run.votes.open(
        event.data["channel_id"], "Deadline vote: approve?", ["approve", "reject"]
    )
    run.state.set("vote_id", vote.id)
    vote.on(changed)
    run.schedule(90, deadline)


def changed(event, ctx):
    vote = ctx.votes.get(event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < 2:
        return
    finish_vote(ctx, vote, "threshold")


def deadline(ctx):
    if ctx.run.status != "active":
        return
    vote = ctx.votes.get(ctx.run.state.get("vote_id"))
    finish_vote(ctx, vote, "deadline")


def finish_vote(ctx, vote, reason):
    counts = vote.results()
    vote.close()
    total = sum(counts.values())
    if total == 0:
        ctx.post_message(ctx.run.state.get("channel"), "Closed by deadline: no quorum.")
        ctx.run.state.set("outcome", "no_quorum")
    else:
        winner = sorted(counts, key=lambda option: -counts[option])[0]
        ctx.run.state.set("outcome", winner)
        ctx.post_message(
            ctx.run.state.get("channel"),
            f"Closed by {reason}. Result: {winner} ({counts})",
        )
    ctx.run.complete()
