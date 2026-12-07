"""4. Multi-step workflow with run-scoped routing. Proves: run-specific
subscriptions with a `where` filter, and the run-state vs policy-state
distinction -- this conversation belongs to the run, the per-user report
count belongs to the policy.

Say `report: something`. The bot acknowledges in the channel. Then start a
thread on your own report message and reply there; reply `resolved` to finish.

Configuration:
  close_word -- the thread reply that closes the report (default 'resolved')
"""

def setup(ctx):
    ctx.on(
        event_type="slack.message",
        handler=begin,
        where={
            "data.channel_id": ctx.config["channel"],
            "data.text": {"starts_with_any_case": "report:"},
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )


def begin(event, ctx):
    text = event.data.get("text", "").strip()
    if not text.lower().startswith("report:"):
        return
    run = ctx.start_run(label="Report review")
    run.state.set(key="report", value=text[len("report:"):].strip())
    run.state.set(key="reporter", value=event.actor_id)
    run.state.set(key="channel", value=event.data["channel_id"])
    # Policy-wide history: what this policy tracks across all its runs.
    # One entry holding a field per member, not a key per member: the whole
    # history reads in one get(), and append() does the read and the write
    # under one lock so two simultaneous reports cannot lose one of them.
    ctx.store.increment(key="reports_total")
    ctx.store.append(
        key="reports_filed",
        field=event.actor_id,
        value={"text": text[len("report:"):].strip()[:200]},
        limit=20,
    )
    # Only messages in this report's thread reach this run.
    run.on(
        event_type="slack.message",
        handler=reply,
        where={
            "data.thread_id": event.data["message_id"],
            # One condition instead of two: not a bot (so this policy never
            # answers its own output) and not a system event.
            "author": "member",
        },
    )
    ctx.post_message(
        target_id=event.data["channel_id"],
        text="Report received. Reply in a thread on your message; say "
        f"'{ctx.config.get('close_word', 'resolved')}' to close.",
    )


def reply(event, ctx):
    text = event.data.get("text", "").strip().lower()
    # Atomic, like the policy-scoped store: run state is the same StateStore
    # with a run attached, so two replies arriving together cannot both read
    # the old value.
    replies = ctx.run.state.increment(key="replies")
    ctx.run.state.set(key="last_reply", value=text)
    if text == str(ctx.config.get("close_word", "resolved")).lower():
        ctx.run.state.set(key="outcome", value="resolved")
        reporter = ctx.run.state.get(key="reporter")
        history = ctx.store.get(key="reports_filed", default={})
        ctx.post_message(
            target_id=ctx.run.state.get(key="channel"),
            text=f"Report closed after {replies} repl(ies). "
            f"Total reports from this person: {len(history.get(reporter, []))}",
        )
        ctx.run.complete()
