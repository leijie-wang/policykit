"""Voting storage and contract, with no knowledge of any platform's UI or API."""
from django.db import transaction
from django.utils import timezone
from policyengine.models import Policy
from policyengine.features.models import Vote, Ballot
from policyengine.state import json_copy


class VotingProvider:
    name = None

    def open(self, vote, target):
        """Create the platform UI and return a JSON binding identifying it."""
        raise NotImplementedError

    def update(self, vote):
        """Render ballots/closed state using a platform-specific implementation."""
        raise NotImplementedError


def tally(vote):
    counts = {option: 0 for option in vote.options}
    for ballot in vote.ballots.all():
        if ballot.value in counts:
            counts[ballot.value] += 1
    return counts


class VoteHandle:
    def __init__(self, ctx, vote):
        self._ctx, self._vote = ctx, vote

    @property
    def id(self):
        return str(self._vote.pk)

    def results(self):
        """Counts, without any built-in pass/fail or majority rule."""
        self._ctx._require("voting")
        return tally(self._vote)

    def ballots(self):
        self._ctx._require("voting")
        return json_copy(list(self._vote.ballots.values("voter", "value")))

    @property
    def status(self):
        self._vote.refresh_from_db(fields=["status"])
        return self._vote.status

    def on(self, handler, event_type="vote.changed"):
        if event_type not in ("vote.changed", "vote.closed"):
            raise ValueError("Voting events are vote.changed or vote.closed")
        return self._ctx.on(event_type, handler, where={"data.vote_id": self.id})

    def close(self):
        self._ctx._effect("voting")
        return close(self._ctx, self._vote)


class Voting:
    def __init__(self, ctx):
        self._ctx = ctx

    def open(self, target, title, options=None, eligible_voters=None):
        """Open one independent choice vote. None means all workspace members may vote."""
        self._ctx._effect("voting")
        options = options if options is not None else ["yes", "no"]
        if (
            not isinstance(options, list)
            or not 2 <= len(options) <= 20
            or any(not isinstance(v, str) or not v or len(v) > 75 for v in options)
            or len(set(options)) != len(options)
        ):
            raise ValueError(
                "A vote needs 2–20 unique text options of at most 75 characters"
            )
        if not isinstance(title, str) or not title or len(title) > 300:
            raise ValueError("A vote title must be 1–300 characters")
        if eligible_voters is not None and (
            not isinstance(eligible_voters, list)
            or any(not isinstance(v, str) for v in eligible_voters)
        ):
            raise ValueError(
                "eligible_voters must be a list of platform user IDs or None"
            )
        provider = self._ctx._platform.voting_provider()
        vote = Vote.objects.create(
            policy=self._ctx._policy,
            run=self._ctx._run,
            provider=provider.name,
            title=title,
            options=options,
            eligible_voters=eligible_voters,
            platform=getattr(self._ctx._platform, "community_platform", None),
        )
        vote.binding = provider.open(vote, target)
        vote.save(update_fields=["binding"])
        return VoteHandle(self._ctx, vote)

    def get(self, vote_id):
        """Access a vote owned by this policy and this run (if one is bound)."""
        self._ctx._require("voting")
        try:
            vote = Vote.objects.get(
                pk=vote_id, policy=self._ctx._policy, run=self._ctx._run
            )
        except (Vote.DoesNotExist, ValueError):
            raise ValueError("No accessible vote with that ID") from None
        return VoteHandle(self._ctx, vote)


def emit_vote_event(vote, event_type, *, actor_id="", source_id="", adapter=None):
    from policyengine.engine import receive_event

    return receive_event(
        vote.policy.community,
        event_type,
        {
            "vote_id": str(vote.pk),
            "run_id": str(vote.run_id) if vote.run_id else None,
            "scope": vote.policy.kind,
        },
        platform=vote.platform,
        actor_id=actor_id,
        source_id=source_id,
        adapter=adapter,
        owner_policy=vote.policy,
    )


@transaction.atomic
def record_ballot(vote, voter, value):
    """Called by trusted integration providers after verifying the platform binding."""
    Policy.objects.select_for_update().get(pk=vote.policy_id)
    vote = Vote.objects.select_for_update().get(pk=vote.pk)
    if (
        not voter
        or "voting" not in vote.policy.capabilities
        or vote.status != "open"
        or not vote.policy.is_active
        or vote.run_id
        and vote.run.status != "active"
    ):
        return False
    if vote.eligible_voters is not None and voter not in vote.eligible_voters:
        return False
    if value not in vote.options:
        return False
    row, created = Ballot.objects.get_or_create(
        vote=vote, voter=voter, defaults={"value": value}
    )
    if not created and row.value == value:
        return False
    if not created:
        row.value = value
        row.save(update_fields=["value", "updated_at"])
    return True


def close(ctx, vote, emit=True):
    changed = Vote.objects.filter(pk=vote.pk, status="open").update(
        status="closed", closed_at=timezone.now()
    )
    vote.refresh_from_db()
    if changed:
        if emit:
            emit_vote_event(
                vote,
                "vote.closed",
                source_id=f"vote:{vote.pk}:closed",
                adapter=ctx._platform,
            )
        try:
            ctx._platform.voting_provider().update(vote)
        except Exception as exc:
            ctx.log(f"Vote closed locally; platform display update failed: {exc}", "warning")
    return tally(vote)


def close_run_votes(ctx, run):
    for vote in Vote.objects.filter(run=run, status="open"):
        # End local acceptance even if the external renderer is unavailable.
        try:
            close(ctx, vote, emit=False)
        except Exception as exc:
            ctx.log(
                f"Vote closed locally; platform display update failed: {exc}", "warning"
            )
