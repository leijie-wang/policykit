"""Optional voting records; core execution does not depend on ballot formats."""
import uuid
from django.db import models


class Vote(models.Model):
    """Optional feature instance. One policy run can have any number of votes.

    `ballot_format` is what one voter is asked to fill in, and there are two
    formats, not four. The retired engine had SelectVote, BooleanVote,
    ChoiceVote and NumberVote; three of those are the same format. BooleanVote
    is a choice between two options, ChoiceVote is a choice among several, and
    NumberVote is one number with no options to attach it to. Only SelectVote
    was structurally different: it stored a candidate AND an option per row,
    i.e. a value for each option, which is what ranking or scoring needs.

      "choose_one" -- the voter picks one option.  Ballot.value is that option.
      "score_each" -- the voter gives each option a number in 1..scale.
                      Ballot.value is {option: number}, built up one click at
                      a time, so a ranking is a score the policy reads as one.

    The names are instructions to the voter, because that is the only thing
    that actually differs between the two, and they are the words a policy
    author would use for them out loud.

    The field is `ballot_format` rather than `ballot` because `vote.ballots`
    are the ballots people cast: a singular that is one letter from a plural
    meaning something else is the trap this engine keeps removing.

    The engine sums; it does not decide. Borda, range voting, instant runoff
    and "highest average" are all readings of the same numbers, and which one
    a community uses is the policy's choice, not the engine's.
    """

    CHOOSE_ONE, SCORE_EACH = "choose_one", "score_each"
    BALLOT_FORMATS = [(CHOOSE_ONE, CHOOSE_ONE), (SCORE_EACH, SCORE_EACH)]

    LIVE, AT_CLOSE = "live", "at_close"
    REVEALS = [(LIVE, LIVE), (AT_CLOSE, AT_CLOSE)]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE)
    run = models.ForeignKey(
        "PolicyRun", models.CASCADE, null=True, related_name="votes"
    )
    platform = models.ForeignKey("CommunityPlatform", models.CASCADE, null=True)
    provider = models.CharField(max_length=100)
    title = models.CharField(max_length=300)
    options = models.JSONField(default=list)
    ballot_format = models.CharField(
        max_length=20, choices=BALLOT_FORMATS, default=CHOOSE_ONE
    )
    scale = models.PositiveSmallIntegerField(null=True)
    """The highest score a voter may give, for score_each. Null for choose_one."""

    reveal = models.CharField(max_length=20, choices=REVEALS, default=LIVE)
    """When the CHANNEL sees the breakdown: while voting, or only once closed.

    A running tally changes how people vote -- the later you vote, the more you
    know -- and that is sometimes the point and sometimes the opposite of it.
    "at_close" shows how many have voted but not what they chose, until the
    vote closes.

    This governs display only. ctx.get_vote(...).results() always returns the
    real numbers, because the policy has to count in order to decide; what it
    does NOT do is put them on a screen.
    """

    eligible_voters = models.JSONField(null=True)
    binding = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="open")
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)


class Ballot(models.Model):
    """One voter's filled-in ballot. Its shape follows the vote's ballot_format."""

    vote = models.ForeignKey(Vote, models.CASCADE, related_name="ballots")
    voter = models.CharField(max_length=255)
    value = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("vote", "voter")
