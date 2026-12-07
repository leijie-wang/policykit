"""2. Voting, completable by one person. Proves: vote feature, Slack
interactivity webhook, vote.changed delivery, run lifecycle.

Say `pk vote`. Click one button. One ballot is enough to close it.

Configuration:
  threshold -- ballots needed to close (default 1, so you can finish alone)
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
            "data.text": {"iprefix": "pk vote"},
            "data.bot_id": {"exists": False},
            "actor_id": {"not": ""},
        },
    )


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk vote":
        return
    run = ctx.runs.start(label="Single-voter decision")
    run.state.set(key="channel", value=event.data["channel_id"])
    vote = run.votes.open(
        target=event.data["channel_id"],
        title="Adopt the proposal?",
        options=["yes", "no"],
        eligible_voters=None,  # None means every workspace member may vote
    )
    vote.on(handler=changed, event_type="vote.changed")


def changed(event, ctx):
    vote = ctx.votes.get(vote_id=event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < int(ctx.config.get("threshold", 1)):
        return
    vote.close()
    winner = sorted(counts, key=lambda option: -counts[option])[0]
    ctx.run.state.set(key="outcome", value=winner)
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Vote closed. Result: {winner} ({counts})",
    )
    ctx.store.increment(key="votes_completed")
    ctx.run.complete()
