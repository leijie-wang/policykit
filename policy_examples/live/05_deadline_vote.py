"""5. Timers and events combined. Proves the principle that the script
chooses its own mechanism: this vote closes on a deadline OR on reaching
a threshold, whichever happens first.

Say `pk deadline`. Either reach `threshold` votes, or wait `deadline_seconds`.
With one real voter, raise the threshold and let the deadline close it, or
use `.local/simulate-vote` to add stand-in ballots.

Configuration:
  deadline_seconds -- when to close regardless of turnout (default 20)
  threshold        -- ballots that close it early (default 2)
"""

def setup(ctx):
    ctx.on("slack.message", start, where={"data.channel_id": "__CHANNEL__"})


def start(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
    if event.data.get("text", "").strip().lower() != "pk deadline":
        return
    seconds = int(ctx.config.get("deadline_seconds", 20))
    threshold = int(ctx.config.get("threshold", 2))
    run = ctx.runs.start("Vote with a deadline")
    run.state.set("channel", event.data["channel_id"])
    vote = run.votes.open(
        event.data["channel_id"],
        f"Deadline vote: approve? ({threshold} to decide, {seconds}s limit)",
        ["approve", "reject"],
    )
    run.state.set("vote_id", vote.id)
    vote.on(changed)
    run.schedule(seconds, deadline)


def changed(event, ctx):
    vote = ctx.votes.get(event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < int(ctx.config.get("threshold", 2)):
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
    ctx.store.increment("deadline_votes_closed")
    ctx.run.complete()
