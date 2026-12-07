"""7. Case review with its own channels. Proves: ctx.create_channel, two
votes with different electorates on one run, sequenced stages, and structured
policy history (ctx.store.append/update) instead of one key per member.

The shape of a real moderation queue: a report opens a private case channel
with the reporter and the moderators, a moderators-only channel beside it,
an intake form (one category vote plus one open question), a conversation in
the case channel, a moderator decision vote, and an announcement.

Say in the watched channel:   report: @someone what they did
Then in the case channel:     press a category button, then type your account.
Then in the mods channel:     moderators press a decision button.

Configuration:
  moderator_role    -- role whose holders moderate (default 'Moderator')
  categories        -- intake categories for the reporter to choose from
  decisions         -- outcomes the moderators choose between
  history_limit     -- how many past cases to keep per member
"""

CATEGORIES = ["harassment", "spam", "off-topic", "other"]
DECISIONS = ["dismiss", "warn", "remove content"]


def setup(ctx):
    # Note what setup does NOT do: it opens no channel. setup runs again on
    # every reinstall, so anything it created would pile up a channel per
    # install. Channels belong to a case, and a case is a run.
    ctx.on(
        event_type="slack.message",
        handler=open_case,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "report:"},
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )


# --------------------------------------------------------------------------
# Stage 1: a report opens a case
# --------------------------------------------------------------------------

def open_case(event, ctx):
    reporter = event.actor_id
    subject = mentioned_user(event.data.get("text", ""))
    if not subject:
        ctx.post_message(
            target_id=event.data["channel_id"],
            text="Name the person in your report, e.g. `report: @someone spamming`.",
        )
        return
    if subject == reporter:
        # A policy may refuse. Refusing out loud is better than a run that
        # exists but means nothing.
        ctx.post_message(
            target_id=event.data["channel_id"], text="You cannot report yourself."
        )
        return

    moderators = moderator_ids(ctx)
    if not moderators:
        ctx.post_message(
            target_id=event.data["channel_id"],
            text="No moderators are configured, so this report cannot be reviewed.",
        )
        return

    # A visible, stable case number. increment() is atomic, so two reports in
    # the same second cannot both be case 4.
    number = ctx.store.increment(key="cases_opened")
    run = ctx.start_run(label=f"Case {number}")

    # Two channels, because the two conversations have different members. The
    # case channel is where the reporter is heard; the mods channel is where
    # the moderators say what they actually think. Collapsing them into one
    # would mean moderators deliberating in front of the reporter.
    case = ctx.create_channel(
        name=f"case-{number}", members=[reporter] + moderators, private=True
    )
    mods = ctx.create_channel(
        name=f"case-{number}-mods", members=moderators, private=True
    )

    run.state.set(key="number", value=number)
    run.state.set(key="reporter", value=reporter)
    run.state.set(key="subject", value=subject)
    run.state.set(key="origin", value=event.data["channel_id"])
    run.state.set(key="case_channel", value=case["id"])
    run.state.set(key="mods_channel", value=mods["id"])
    run.state.set(key="moderators", value=moderators)
    run.state.set(key="stage", value="category")
    run.state.set(key="transcript", value=[])

    ctx.post_message(
        target_id=event.data["channel_id"],
        text=f"Case {number} opened in a private channel. Continue there.",
    )
    ctx.post_message(
        target_id=case["id"],
        text=f"*Case {number}.* <@{reporter}> reported <@{subject}>.\n"
        f"Step 1: choose a category below. Step 2: describe what happened in "
        f"your own words -- your next message here is recorded as your account.",
    )

    # Stage 1 of the intake form is a vote with exactly one eligible voter.
    # The voting feature already does buttons, eligibility and one-ballot-per
    # -person, so a single-respondent form needs no separate question feature.
    category = run.open_vote(
        target=case["id"],
        title=f"Case {number}: what kind of problem is this?",
        options=list(ctx.config.get("categories", CATEGORIES)),
        eligible_voters=[reporter],
    )
    run.state.set(key="category_vote", value=category.id)
    category.on(event_type="vote.changed", handler=on_category)

    # The conversation itself: everything either side says in the case channel
    # is kept with the case. Two listeners, not one, because the moderators'
    # channel is a different conversation with a different audience.
    run.on(
        event_type="slack.message",
        handler=on_case_message,
        where={
            "data.channel_id": case["id"],
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )
    run.on(
        event_type="slack.message",
        handler=on_mod_message,
        where={
            "data.channel_id": mods["id"],
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )


# --------------------------------------------------------------------------
# Stage 2: the intake form
# --------------------------------------------------------------------------

def on_category(event, ctx):
    """The reporter picked a category. The event carries ids, so re-read it."""
    vote = ctx.get_vote(vote_id=event.data["vote_id"])
    chosen = [option for option, count in vote.results().items() if count]
    if not chosen:
        return
    ctx.run.state.set(key="category", value=chosen[0])
    ctx.run.state.set(key="stage", value="account")
    vote.close()
    ctx.post_message(
        target_id=ctx.run.state.get(key="case_channel"),
        text=f"Category recorded: *{chosen[0]}*. Now describe what happened.",
    )


def on_case_message(event, ctx):
    """Every message in the case channel, from either side."""
    reporter = ctx.run.state.get(key="reporter")
    speaker = "reporter" if event.actor_id == reporter else "moderator"
    # Appending under the run's lock: the reporter and a moderator typing at
    # once cannot overwrite each other's line.
    ctx.run.state.append(
        key="transcript",
        value={"who": event.actor_id, "role": speaker, "text": event.data.get("text", "")},
    )
    if ctx.run.state.get(key="stage") != "account" or speaker != "reporter":
        return
    # The open-ended answer is the reporter's first message after the
    # category. It is kept on the RUN, not in the policy's long-lived
    # history: see record_outcome for why.
    ctx.run.state.set(key="account", value=event.data.get("text", ""))
    ctx.run.state.set(key="stage", value="deliberation")
    ctx.post_message(
        target_id=ctx.run.state.get(key="case_channel"),
        text="Thank you. The moderators are reviewing this now.",
    )
    start_deliberation(ctx)


def start_deliberation(ctx):
    # ctx.run is already this case's handle: run listeners bind it. Looking
    # the run up again by id would work and would be one query for nothing.
    run = ctx.run
    number = run.state.get(key="number")
    moderators = run.state.get(key="moderators")
    subject = run.state.get(key="subject")
    # What the moderators are told about the person: a count and the
    # categories, never the text of other people's reports.
    prior = prior_cases(ctx, subject)
    ctx.post_message(
        target_id=run.state.get(key="mods_channel"),
        text=f"*Case {number}* -- <@{subject}>, reported for "
        f"*{run.state.get(key='category')}*.\n"
        f"> {run.state.get(key='account')}\n"
        f"Prior cases about this person: {prior['count']}"
        + (f" ({', '.join(prior['categories'])})" if prior["categories"] else "")
        + "\nDiscuss here, then vote. The reporter cannot see this channel.",
    )
    decision = run.open_vote(
        target=run.state.get(key="mods_channel"),
        title=f"Case {number}: decision",
        options=list(ctx.config.get("decisions", DECISIONS)),
        eligible_voters=moderators,
    )
    run.state.set(key="decision_vote", value=decision.id)
    decision.on(event_type="vote.changed", handler=on_decision)


def on_mod_message(event, ctx):
    """The moderators' own conversation, kept separately from the case channel."""
    ctx.run.state.append(
        key="deliberation",
        value={"who": event.actor_id, "text": event.data.get("text", "")},
    )


# --------------------------------------------------------------------------
# Stage 3: the decision
# --------------------------------------------------------------------------

def on_decision(event, ctx):
    vote = ctx.get_vote(vote_id=event.data["vote_id"])
    results = vote.results()
    cast = sum(results.values())
    electorate = len(ctx.run.state.get(key="moderators"))
    # The rule is the policy's, not the engine's: a majority of the
    # moderators who were asked, not of those who have answered so far.
    if not cast:
        return
    leader = max(results, key=lambda option: results[option])
    # A majority of the moderators who were ASKED, not of those who have
    # answered so far. With the second rule the first moderator to press a
    # button always wins, because one of one is a majority.
    if results[leader] * 2 <= electorate:
        return
    vote.close()
    ctx.run.state.set(key="decision", value=leader)
    announce(ctx, leader, results[leader], electorate)
    record_outcome(ctx, leader)
    ctx.run.complete()


def announce(ctx, decision, votes_for, electorate):
    number = ctx.run.state.get(key="number")
    ctx.post_message(
        target_id=ctx.run.state.get(key="case_channel"),
        text=f"*Case {number} decided: {decision}.* "
        f"({votes_for} of {electorate} moderators.)",
    )
    # The channel the report came from learns that a case closed, and nothing
    # else: who reported whom is not announced in public.
    ctx.post_message(
        target_id=ctx.run.state.get(key="origin"),
        text=f"Case {number} is closed.",
    )


def record_outcome(ctx, decision):
    """Two history variables, one field per member, metadata only.

    Shape: `reports_filed` and `reports_received` are each ONE state entry
    holding a field per member, instead of a `reports_by:<id>` key per person.
    One concept, one entry, and the whole history readable in one get().

    What is stored is deliberately thin: case number, category, outcome. The
    reporter's account and the moderators' discussion stay on the run, which
    belongs to the case, and are not copied into a per-member record that
    every later case would read. A count alone is too little to moderate
    with; the full text of every past complaint about somebody is more than a
    later decision needs.
    """
    limit = int(ctx.config.get("history_limit", 20))
    # The case NUMBER is the pointer, not the run id: a completed run cannot
    # be reopened, so a run id in the history would point at something the
    # policy can no longer follow.
    entry = {
        "case": ctx.run.state.get(key="number"),
        "category": ctx.run.state.get(key="category"),
        "decision": decision,
    }
    ctx.store.append(
        key="reports_filed",
        field=ctx.run.state.get(key="reporter"),
        value=entry,
        limit=limit,
    )
    ctx.store.append(
        key="reports_received",
        field=ctx.run.state.get(key="subject"),
        value=entry,
        limit=limit,
    )
    ctx.store.update(
        key="case_index",
        field=str(entry["case"]),
        value={"decision": decision, "category": entry["category"]},
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def prior_cases(ctx, user_id):
    """What this policy knows about one person, from its own state only.

    There is no search over other policies or over past runs: ctx.store is
    scoped to this policy, so "the report history" is exactly what this
    policy wrote. That is the privacy boundary -- a policy cannot read
    another policy's cases, and nothing here reaches the raw event log.
    """
    history = ctx.store.get(key="reports_received", default={}) or {}
    mine = history.get(user_id, [])
    return {
        "count": len(mine),
        "categories": sorted({c.get("category") for c in mine if c.get("category")}),
    }


def moderator_ids(ctx):
    role = str(ctx.config.get("moderator_role", "Moderator")).lower()
    return [
        member.id
        for member in ctx.get_members()
        if any(r.lower() == role for r in member.roles)
    ]


def mentioned_user(text):
    """Pull the first <@U...> mention out of the report text."""
    start = text.find("<@")
    if start < 0:
        return ""
    end = text.find(">", start)
    if end < 0:
        return ""
    # Slack writes <@U123> and sometimes <@U123|name>.
    return text[start + 2 : end].split("|")[0].strip()
