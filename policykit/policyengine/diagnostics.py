"""Automatic execution records, so a failed policy can be read instead of guessed at.

The engine is not trying to make failure impossible. A policy script -- very
often written by the coding agent -- will raise, will filter on a field that
is not there, will call a platform method with the wrong argument. That is
expected. What is not acceptable is a failure you cannot see: a Slack message
that produces nothing, with the reason sitting in a server log the author
cannot reach.

So every attempt to run script code writes one row here, pass or fail, with no
cooperation from the script. `ctx.log()` still exists for what only the author
knows ("quorum not reached, waiting"); this module covers what the engine
knows and the author should not have to repeat.

The one thing that needs care is the traceback. A policy runs as a string
compiled under RestrictedPython with filename "<policy_script>", so Python
cannot find its source and a normal traceback shows the policy's lines with no
text at all -- the least useful part of the trace is the only part that
matters. `script_frames` fills the text back in from the revision's own code.
"""
import logging
import time
import traceback as traceback_module

logger = logging.getLogger(__name__)

SCRIPT_FILENAME = "<policy_script>"
# A failure with this many wrong conditions was never meant to match; only a
# near miss is worth a row.
NEAR_MISS_CONDITIONS = 1
# For a text operator, how much of the expected text the event must already
# match before the miss counts as a mistake rather than a different command.
NEAR_MISS_SHARE = 0.5
NEAR_MISS_PREFIX = 3


def script_frames(exc, script_code):
    """The policy's own traceback frames, each with its line of source text.

    Engine frames are dropped. Whoever reads this has to fix the script, and
    `policyengine/engine.py:131` tells them nothing they can act on.
    """
    lines = (script_code or "").splitlines()
    frames = []
    for frame in traceback_module.extract_tb(exc.__traceback__):
        if frame.filename != SCRIPT_FILENAME:
            continue
        number = frame.lineno or 0
        text = lines[number - 1].strip() if 0 < number <= len(lines) else ""
        frames.append({"line": number, "text": text, "function": frame.name})
    return frames


def format_frames(frames, error):
    if not frames:
        return error
    body = "\n".join(
        f"  line {f['line']}, in {f['function']}\n    {f['text']}" for f in frames
    )
    return f"Traceback (policy script):\n{body}\n{error}"


def describe(exc):
    return f"{type(exc).__name__}: {exc}"


def record(
    policy,
    phase,
    *,
    status,
    handler="",
    revision=None,
    run=None,
    event=None,
    exc=None,
    script_code=None,
    duration_ms=None,
    detail=None,
):
    """Write one row. Never raises: a broken diagnostic must not break a policy."""
    from policyengine.models import PolicyDiagnostic

    error, frames = "", []
    if exc is not None:
        error = describe(exc)
        frames = script_frames(exc, script_code)
    try:
        return PolicyDiagnostic.objects.create(
            policy=policy,
            revision=revision,
            run=run,
            event=event,
            phase=phase,
            handler=handler or "",
            status=status,
            error=error,
            traceback=format_frames(frames, error) if exc is not None else "",
            source=frames,
            duration_ms=duration_ms,
            detail=detail or {},
        )
    except Exception:
        logger.exception("Could not record diagnostic for policy %s", policy.pk)
        return None


class timed:
    """Context manager reporting how long script code ran, in milliseconds.

    Stops on exit, including the exit caused by an exception, so a failure's
    duration is the time until it raised and not the time until someone got
    round to reading it.
    """

    def __init__(self):
        self.started = time.monotonic()
        self.stopped = None

    def __enter__(self):
        self.started = time.monotonic()
        return self

    def __exit__(self, *exc_info):
        self.stopped = time.monotonic()
        return False

    @property
    def ms(self):
        end = self.stopped if self.stopped is not None else time.monotonic()
        return int((end - self.started) * 1000)


def is_near(report):
    """Was this miss a mistake, or a different command altogether?

    This matters more than it looks. Several policies normally watch one
    channel and differ only in their command prefix, so without a second
    test every message in that channel writes one row per policy: `pk vot`
    in a channel with seven policies produced seven "did not fire" rows, six
    of them about commands the message was never trying to use.

    So a text operator has to be close: the event must already match at
    least half of what the filter wanted. `pk vot` against `pk vote` is a
    typo and is reported; against `pk deadline` it is simply another
    command, and is not. An EQUALITY miss is always reported -- a wrong
    channel id or vote id shares no prefix with the right one, and that is
    the case most worth hearing about.
    """
    from policyengine.events import TEXT_OPERATORS

    if report["operator"] not in TEXT_OPERATORS:
        return True
    actual, expected = report["actual"], report["expected"]
    if not isinstance(actual, str) or not isinstance(expected, str):
        return True
    actual, expected = actual.casefold(), expected.casefold()
    shared = 0
    for mine, theirs in zip(actual, expected):
        if mine != theirs:
            break
        shared += 1
    return shared >= max(NEAR_MISS_PREFIX, len(expected) * NEAR_MISS_SHARE)


def record_near_miss(subscription, event, reports):
    """A candidate subscription that missed by one condition.

    Recorded on the engine's own initiative because "my policy did not fire"
    is otherwise unanswerable from outside the process. Bounded twice over:
    by the number of failed conditions, and by whether the one that failed
    looks like a mistake -- see is_near.
    """
    from policyengine.models import PolicyDiagnostic

    if len(reports) != NEAR_MISS_CONDITIONS or not is_near(reports[0]):
        return None
    report = reports[0]
    return record(
        subscription.policy,
        PolicyDiagnostic.MATCH,
        status=PolicyDiagnostic.SKIPPED,
        handler=subscription.handler,
        revision=subscription.revision,
        run=subscription.run,
        event=event,
        detail={
            "reason": "one condition did not match",
            "event_type": event.event_type,
            "subscription": str(subscription.pk),
            "failed": report,
            "conditions": subscription.conditions,
        },
    )


def report(
    policy=None,
    *,
    community=None,
    run=None,
    status=None,
    phase=None,
    since=None,
    oldest_first=False,
    limit=50,
):
    """The retrieval side: what a reader asks to find out why a policy failed.

    Two independent dials, because there are two kinds of reader.

    A screen wants the newest rows first and only the first page: that is the
    default. A program wants to tail -- "everything that has happened since I
    last looked" -- and passes `oldest_first=True` with `since` set to the
    `at` of the last row it saw, then asks again while it keeps receiving full
    pages. Tailing newest-first would be unsafe: if more rows arrived than fit
    in `limit`, the reader's cursor would advance past rows it never saw.

    The order is a separate argument rather than inferred from `since`,
    because a reader's first call has no cursor yet and would otherwise get
    its one page in the wrong direction.

    No reader of the live records exists yet (the coding agent reads its
    rehearsal, and nothing watches an installed policy), so this is the
    surface that side has to be written against.
    """
    from policyengine.models import PolicyDiagnostic

    rows = PolicyDiagnostic.objects.select_related("policy", "revision", "run")
    if policy is not None:
        rows = rows.filter(policy=policy)
    if community is not None:
        rows = rows.filter(policy__community=community)
    if run is not None:
        rows = rows.filter(run=run)
    if status:
        rows = rows.filter(status=status)
    if phase:
        rows = rows.filter(phase=phase)
    if since is not None:
        rows = rows.filter(created_at__gt=since)
    order = "created_at" if oldest_first else "-created_at"
    return [as_dict(row) for row in rows.order_by(order, "pk")[: max(1, int(limit))]]


def as_dict(row):
    return {
        "id": str(row.pk),
        "at": row.created_at.isoformat(),
        "policy": row.policy_id,
        "policy_name": row.policy.name,
        "revision": row.revision.number if row.revision_id else None,
        # The row id too, not just the per-policy number: a reader that wants
        # the source that ran has to be able to ask for that revision.
        "revision_id": row.revision_id,
        "run": str(row.run_id) if row.run_id else None,
        "event": str(row.event_id) if row.event_id else None,
        "phase": row.phase,
        "handler": row.handler,
        "status": row.status,
        "error": row.error,
        "traceback": row.traceback,
        "source": row.source,
        "duration_ms": row.duration_ms,
        "detail": row.detail,
    }


def trim(keep_per_policy):
    """Diagnostics are debugging output, not an audit trail; cap them per policy."""
    from policyengine.models import PolicyDiagnostic

    removed = 0
    policies = PolicyDiagnostic.objects.values_list("policy_id", flat=True).distinct()
    for policy_id in list(policies):
        stale = PolicyDiagnostic.objects.filter(
            pk__in=PolicyDiagnostic.objects.filter(policy_id=policy_id)
            .order_by("-created_at")
            .values_list("pk")[keep_per_policy:]
        )
        removed += stale.delete()[0]
    return removed
