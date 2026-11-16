def setup(ctx):
    ctx.on("message_posted", moderate)


def moderate(event, ctx):
    if "spam" in event.data.get("text", "").lower():
        ctx.reject()
    else:
        ctx.approve()
