"""4. Timers and events combined. Proves the principle that the script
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
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "pk deadline"},
            "author": "member",  # not a bot, so this never answers itself
        },
    )


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk deadline":
        return
    seconds = int(ctx.config.get("deadline_seconds", 20))
    threshold = int(ctx.config.get("threshold", 2))
    run = ctx.start_run(label="Vote with a deadline")
    run.state.set(key="channel", value=event.data["channel_id"])
    vote = run.open_vote(
        target=event.data["channel_id"],
        title=f"Deadline vote: approve? ({threshold} to decide, {seconds}s limit)",
        options=["approve", "reject"],
        ballot_format="choose_one",
        # Nobody sees the split until it closes. With a deadline and a
        # threshold, a visible tally tells the last voter whether their
        # ballot decides it, which is a different vote from the one the
        # policy meant to hold. Each voter still gets their own choice
        # confirmed privately.
        reveal="at_close",
        eligible_voters=None,
    )
    run.state.set(key="vote_id", value=vote.id)
    run.state.set(key="vote_message", value=vote.message_id)
    vote.on(event_type="vote.changed", handler=changed)
    run.schedule(delay_seconds=seconds, handler=deadline)


def changed(event, ctx):
    vote = ctx.get_vote(vote_id=event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < int(ctx.config.get("threshold", 2)):
        return
    finish_vote(ctx=ctx, vote=vote, reason="threshold")


def deadline(event, ctx):
    if ctx.run.status != "active":
        return
    vote = ctx.get_vote(vote_id=ctx.run.state.get(key="vote_id"))
    finish_vote(ctx=ctx, vote=vote, reason="deadline")


def finish_vote(ctx, vote, reason):
    counts = vote.results()
    vote.close()
    total = sum(counts.values())
    if total == 0:
        ctx.post_message(
            target_id=ctx.run.state.get(key="channel"),
            text="Closed by deadline: no quorum.",
            thread_id=ctx.run.state.get(key="vote_message"),
        )
        ctx.run.state.set(key="outcome", value="no_quorum")
    else:
        winner = sorted(counts, key=lambda option: -counts[option])[0]
        ctx.run.state.set(key="outcome", value=winner)
        ctx.post_message(
            target_id=ctx.run.state.get(key="channel"),
            text=f"Closed by {reason}. Result: {winner} ({counts})",
            thread_id=ctx.run.state.get(key="vote_message"),
        )
    ctx.store.increment(key="deadline_votes_closed")
    ctx.run.complete()
