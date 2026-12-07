"""7. A scored ballot. Proves: ballot_format="score_each" -- one value per option per
voter, which is the one shape single choice cannot express, and the reason
the retired engine had a separate SelectVote.

Say `pk budget`. Each voter rates every item from 1 to `scale`. Rating is
done one button at a time, and each press adds to that person's ballot
rather than replacing it, so a half-finished ballot is a real ballot.

The policy decides what the numbers mean. This one funds by highest average
-- not highest total -- because a total rewards an item that more people
happened to rate, and a community that wanted the opposite would read the
same ballots differently.

Configuration:
  items            -- what is being rated
  scale            -- highest score a voter may give (default 5)
  deadline_seconds -- when rating closes
  minimum_average  -- average a item must reach to be funded
"""

ITEMS = ["parks", "roads", "library"]


def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "pk budget"},
            "author": "member",  # not a bot, so this never answers itself
        },
    )


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk budget":
        return
    items = [str(item) for item in ctx.config.get("items", ITEMS)]
    if len(items) < 2:
        return
    seconds = int(ctx.config.get("deadline_seconds", 30))
    run = ctx.start_run(label="Budget rating")
    run.state.set(key="channel", value=event.data["channel_id"])
    vote = run.open_vote(
        target=event.data["channel_id"],
        title=f"Rate each item. Rating closes in {seconds}s.",
        options=items,
        # The whole point of this example. With "choose_one" a voter could
        # name a single favourite; here they say something about every item.
        ballot_format="score_each",
        scale=int(ctx.config.get("scale", 5)),
        # Averages mid-rating would be read as results when they are not even
        # a complete ballot. Each rater is told privately what they have
        # scored so far and what they still owe.
        reveal="at_close",
        eligible_voters=None,
    )
    run.state.set(key="vote_id", value=vote.id)
    run.state.set(key="vote_message", value=vote.message_id)
    # No vote.changed handler at all: a scored ballot arrives in pieces, so
    # there is no moment during rating when a count means anything. The
    # deadline is the only place a decision can honestly be made.
    run.schedule(delay_seconds=seconds, handler=close_rating)


def close_rating(event, ctx):
    if ctx.run.status != "active":
        return
    vote = ctx.get_vote(vote_id=ctx.run.state.get(key="vote_id"))
    totals = vote.results()
    ballots = vote.ballots()
    vote.close()
    if not ballots:
        ctx.post_message(
            target_id=ctx.run.state.get(key="channel"),
            text="Budget rating closed: nobody rated anything.",
            thread_id=ctx.run.state.get(key="vote_message"),
        )
        ctx.run.state.set(key="outcome", value="no_quorum")
        ctx.run.complete()
        return

    # results() sums, which is not the rule this policy wants, so it reads the
    # raw ballots instead. The engine deliberately offers no averaging, no
    # quota and no winner -- only the numbers.
    raters = {option: 0 for option in totals}
    for ballot in ballots:
        for option, score in ballot["value"].items():
            if option in raters:
                raters[option] = raters[option] + 1
    averages = {
        option: round(totals[option] / raters[option], 2) if raters[option] else 0
        for option in totals
    }
    minimum = float(ctx.config.get("minimum_average", 3.0))
    funded = sorted(
        [option for option in averages if averages[option] >= minimum],
        key=lambda option: -averages[option],
    )
    ctx.run.state.set(key="averages", value=averages)
    ctx.run.state.set(key="raters", value=raters)
    ctx.run.state.set(key="funded", value=funded)
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Rating closed after {len(ballots)} ballot(s). "
        f"Averages: {averages}. "
        + (
            f"Funded (average at least {minimum}): {', '.join(funded)}."
            if funded
            else f"Nothing reached an average of {minimum}."
        ),
        thread_id=ctx.run.state.get(key="vote_message"),
    )
    ctx.store.increment(key="budgets_decided")
    ctx.run.complete()
