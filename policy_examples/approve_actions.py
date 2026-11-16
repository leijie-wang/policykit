def setup(ctx):
    ctx.on("*", decide)


def decide(event, ctx):
    ctx.approve()
