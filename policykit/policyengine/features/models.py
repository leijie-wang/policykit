"""Optional voting records; core execution does not depend on ballot types."""
import uuid
from django.db import models


class Vote(models.Model):
    """Optional feature instance. One policy run can have any number of votes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE)
    run = models.ForeignKey(
        "PolicyRun", models.CASCADE, null=True, related_name="votes"
    )
    platform = models.ForeignKey("CommunityPlatform", models.CASCADE, null=True)
    provider = models.CharField(max_length=100)
    title = models.CharField(max_length=300)
    options = models.JSONField(default=list)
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
