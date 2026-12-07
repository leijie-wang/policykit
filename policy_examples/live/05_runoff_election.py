"""5. A multi-round election inside ONE run. Proves that a run is one
governance PROCESS, not one vote: a run may own several votes in sequence,
and the run's state is what carries the election from round to round.

Say `pk election`. Round 1 opens among `candidates`. If someone clears
`majority` of the ballots cast, they win outright. Otherwise the top two go
to a runoff, and the runoff is decided by a plain plurality.

Either reach the deadline or let turnout decide; `.local/simulate-vote` can
add stand-in ballots so one person can drive both rounds.

Configuration:
  candidates     -- list of names on the round 1 ballot
  round_seconds  -- how long each round stays open
  majority       -- fraction of ballots cast needed to win in round 1
"""

def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=start,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "pk election"},
            "author": "member",  # not a bot, so this never answers itself
        },
    )


def candidates(ctx):
    names = ctx.config.get("candidates", ["ana", "ben", "cleo"])
    return [str(name) for name in names]


def round_seconds(ctx):
    return int(ctx.config.get("round_seconds", 30))


def electorate(ctx):
    """The denominator for 'majority', and it must not move while voting.

    Ballots cast is NOT a valid denominator. Testing counts[leader] > cast/2
    after each ballot declares the very first voter the winner, because
    1 > 0.5 * 1. That is the bug this function exists to prevent, and it is
    the kind of mistake every policy has to avoid on its own, since the
    engine deliberately ships no majority rule.
    """
    return max(len(ctx.get_members()), 1)


def wins_outright(ctx, counts, leader):
    share = float(ctx.config.get("majority", 0.5))
    return counts[leader] > electorate(ctx) * share


def open_round(ctx, run, number, options):
    """Open one round on the given run and remember which vote it is.

    `run` is passed in rather than read from `ctx.run`, because ctx.run is
    only set when the engine delivers an event that already belongs to a run.
    In the handler that CREATES the run, ctx.run is still None -- only the
    handle returned by ctx.start_run() works there.

    Note what is stored where. `round` and `vote_id` are run state: they
    belong to this election and die with it. There is no separate run per
    round, so nothing has to be correlated afterwards.
    """
    vote = run.open_vote(
        target=run.state.get(key="channel"),
        title=f"Round {number}: {', '.join(options)}",
        options=options,
        ballot_format="choose_one",
        # A secret ballot, because a visible count in round 1 is an invitation
        # to vote for whoever is already ahead.
        reveal="at_close",
        eligible_voters=None,
    )
    run.state.set(key="round", value=number)
    run.state.set(key="vote_id", value=vote.id)
    run.state.set(key="vote_message", value=vote.message_id)
    vote.on(event_type="vote.changed", handler=ballot_cast)
    run.schedule(delay_seconds=round_seconds(ctx), handler=round_deadline)
    return vote


def start(event, ctx):
    if event.data.get("text", "").strip().lower() != "pk election":
        return
    options = candidates(ctx)
    if len(options) < 2:
        return
    run = ctx.start_run(label="Runoff election")
    run.state.set(key="channel", value=event.data["channel_id"])
    ctx.post_message(
        target_id=event.data["channel_id"],
        text=f"Election open. Round 1 runs for {round_seconds(ctx)}s.",
    )
    open_round(ctx=ctx, run=run, number=1, options=options)


def ballot_cast(event, ctx):
    # A late ballot from round 1 must never decide round 2. The vote id in run
    # state is the only thing that says which round is current.
    if event.data["vote_id"] != ctx.run.state.get(key="vote_id"):
        return
    vote = ctx.get_vote(vote_id=event.data["vote_id"])
    counts = vote.results()
    cast = sum(counts.values())
    if cast == 0:
        return
    leader = sorted(counts, key=lambda name: -counts[name])[0]
    if ctx.run.state.get(key="round") == 1 and wins_outright(ctx, counts, leader):
        # Called early, but only against the whole electorate.
        declare(ctx=ctx, winner=leader, reason="majority in round 1")
        return
    # Otherwise nothing is decided until the round's deadline: a plurality is
    # only meaningful once voting has stopped.
    return


def round_deadline(event, ctx):
    if ctx.run.status != "active":
        return
    vote = ctx.get_vote(vote_id=ctx.run.state.get(key="vote_id"))
    counts = vote.results()
    vote.close()
    cast = sum(counts.values())
    if cast == 0:
        ctx.post_message(
            target_id=ctx.run.state.get(key="channel"),
            text="Election closed: nobody voted.",
            thread_id=ctx.run.state.get(key="vote_message"),
        )
        ctx.run.state.set(key="outcome", value="no_quorum")
        ctx.run.complete()
        return
    ranked = sorted(counts, key=lambda name: -counts[name])
    if ctx.run.state.get(key="round") == 2:
        declare(ctx=ctx, winner=ranked[0], reason="plurality in the runoff")
        return
    if wins_outright(ctx, counts, ranked[0]):
        declare(ctx=ctx, winner=ranked[0], reason="majority in round 1")
        return
    if len(ranked) <= 2:
        # A runoff between the same two candidates would never terminate.
        declare(ctx=ctx, winner=ranked[0], reason="plurality, no runoff possible")
        return
    # No majority: the top two advance. THIS is the second round -- a new vote
    # on the same run, which is why the audit trail stays in one place.
    finalists = ranked[:2]
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"No majority ({counts}). Runoff between {finalists[0]} and {finalists[1]}.",
        thread_id=ctx.run.state.get(key="vote_message"),
    )
    ctx.run.state.set(key="round_1_counts", value=counts)
    open_round(ctx=ctx, run=ctx.run, number=2, options=finalists)


def declare(ctx, winner, reason):
    ctx.get_vote(vote_id=ctx.run.state.get(key="vote_id")).close()
    ctx.run.state.set(key="outcome", value=winner)
    ctx.post_message(
        target_id=ctx.run.state.get(key="channel"),
        text=f"Elected: {winner} ({reason}).",
        thread_id=ctx.run.state.get(key="vote_message"),
    )
    ctx.store.increment(key="elections_decided")
    ctx.run.complete()
