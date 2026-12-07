"""Optional voting records; core execution does not depend on ballot types."""
import uuid
from django.db import models


class Vote(models.Model):
    """Optional feature instance. One policy run can have any number of votes.

    `ballot` is the SHAPE of one person's ballot, and there are two, not four.
    The retired engine had SelectVote, BooleanVote, ChoiceVote and NumberVote;
    three of those are the same shape. BooleanVote is a choice between two
    options, ChoiceVote is a choice among several, and NumberVote is one
    number with no options to attach it to. Only SelectVote was structurally
    different: it stored a candidate AND an option per row, i.e. a value for
    each option, which is what ranking or scoring needs.

      "one"   -- the voter picks one option.  Ballot.value is that option.
      "score" -- the voter gives each option a number in 1..scale.
                 Ballot.value is {option: number}, built up one click at a
                 time, so a ranking is just a score the policy reads as one.

    The engine sums; it does not decide. Borda, range voting, instant runoff
    and "highest average" are all readings of the same numbers, and which one
    a community uses is the policy's choice, not the engine's.
    """

    ONE, SCORE = "one", "score"
    BALLOTS = [(ONE, ONE), (SCORE, SCORE)]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE)
    run = models.ForeignKey(
        "PolicyRun", models.CASCADE, null=True, related_name="votes"
    )
    platform = models.ForeignKey("CommunityPlatform", models.CASCADE, null=True)
    provider = models.CharField(max_length=100)
    title = models.CharField(max_length=300)
    options = models.JSONField(default=list)
    ballot = models.CharField(max_length=20, choices=BALLOTS, default=ONE)
    scale = models.PositiveSmallIntegerField(null=True)
    eligible_voters = models.JSONField(null=True)
    binding = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="open")
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)


class Ballot(models.Model):
    vote = models.ForeignKey(Vote, models.CASCADE, related_name="ballots")
    voter = models.CharField(max_length=255)
    value = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("vote", "voter")
