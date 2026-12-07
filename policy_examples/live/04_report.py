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
    ctx.on("slack.message", begin, where={"data.channel_id": "__CHANNEL__"})


def begin(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
    text = event.data.get("text", "").strip()
    if not text.lower().startswith("report:"):
        return
    run = ctx.runs.start("Report review")
    run.state.set("report", text[len("report:"):].strip())
    run.state.set("reporter", event.actor_id)
    run.state.set("channel", event.data["channel_id"])
    run.state.set("replies", 0)
    # Policy-wide history: what this policy tracks across all its runs.
    ctx.store.increment("reports_total")
    ctx.store.increment("reports_by:" + event.actor_id)
    # Only messages in this report's thread reach this run.
    run.on("slack.message", reply, where={"data.thread_id": event.data["message_id"]})
    ctx.post_message(
        event.data["channel_id"],
        "Report received. Reply in a thread on your message; say "
        f"'{ctx.config.get('close_word', 'resolved')}' to close.",
    )


def reply(event, ctx):
    if event.data.get("bot_id") or not event.actor_id:
        return
    text = event.data.get("text", "").strip().lower()
    replies = (ctx.run.state.get("replies") or 0) + 1
    ctx.run.state.set("replies", replies)
    ctx.run.state.set("last_reply", text)
    if text == str(ctx.config.get("close_word", "resolved")).lower():
        ctx.run.state.set("outcome", "resolved")
        ctx.post_message(
            ctx.run.state.get("channel"),
            f"Report closed after {replies} repl(ies). "
            f"Total reports from this person: {ctx.store.get('reports_by:' + ctx.run.state.get('reporter'))}",
        )
        ctx.run.complete()
