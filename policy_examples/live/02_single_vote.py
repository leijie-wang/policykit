"""2. Voting, completable by one person. Proves: vote feature, Slack
interactivity webhook, vote.changed delivery, run lifecycle.

Say `pk vote`. Click one button. One ballot is enough to close it.

Configuration:
  threshold -- ballots needed to close (default 1, so you can finish alone)
"""

def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "pk vote"},
            "author": "member",  # not a bot, so this never answers itself
        },
    )


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk vote":
        return
    run = ctx.start_run(label="Single-voter decision")
    run.state.set(key="channel", value=event.data["channel_id"])
    vote = run.open_vote(
        target=event.data["channel_id"],
        title="Adopt the proposal?",
        options=["yes", "no"],
        # Stated rather than defaulted: each voter picks one option. The
        # other format is ballot_format="score_each" -- see 07_scored_budget.
        ballot_format="choose_one",
        # The channel watches this one's tally change, which is fine for a
        # show of hands. 04_deadline_vote hides it instead -- see there.
        reveal="live",
        eligible_voters=None,  # None means every workspace member may vote
    )
    run.state.set(key="vote_message", value=vote.message_id)
    vote.on(event_type="vote.changed", handler=changed)


def changed(event, ctx):
    vote = ctx.get_vote(vote_id=event.data["vote_id"])
    counts = vote.results()
    if sum(counts.values()) < int(ctx.config.get("threshold", 1)):
        return
    vote.close()
    winner = sorted(counts, key=lambda option: -counts[option])[0]
    ctx.run.state.set(key="outcome", value=winner)
    # The outcome replies to the vote itself rather than adding another line
    # to the channel: a decision belongs next to the ballot it came from.
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Vote closed. Result: {winner} ({counts})",
        thread_id=ctx.run.state.get(key="vote_message"),
    )
    ctx.store.increment(key="votes_completed")
    ctx.run.complete()
