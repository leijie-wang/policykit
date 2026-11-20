"""Durable runtime records. Imported by models.py so this remains one Django app."""
import uuid
from django.db import models
from django.db.models import Q


def default_capabilities():
    # Explicit own-policy capabilities; never grants access to another policy.
    return [
        "state.policy.read",
        "state.policy.write",
        "state.run.read",
        "state.run.write",
        "runs.manage",
        "events.listen",
        "schedule",
        "platform.read",
        "platform.post_message",
        "voting",
    ]


class PolicyRevision(models.Model):
    policy = models.ForeignKey("Policy", models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    script_code = models.TextField()
    configuration = models.JSONField(default=dict)
    capabilities = models.JSONField(default=default_capabilities)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValueError("Policy revisions are immutable; publish a new revision")
        super().save(*args, **kwargs)

    class Meta:
        unique_together = ("policy", "number")


class PolicyEvent(models.Model):
    """One occurrence, independent of how many policies or runs subscribe."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey("Community", models.CASCADE)
    platform = models.ForeignKey("CommunityPlatform", models.CASCADE, null=True)
    owner_policy = models.ForeignKey(
        "Policy", models.CASCADE, null=True, related_name="private_events"
    )
    event_type = models.CharField(max_length=150, db_index=True)
    source_id = models.CharField(max_length=255, blank=True)
    mode = models.CharField(max_length=20, default="observed")
    data = models.JSONField(default=dict)
    actor_id = models.CharField(max_length=255, blank=True)
    action = models.ForeignKey("BaseAction", models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["community", "source_id"],
                condition=~Q(source_id=""),
                name="unique_policy_event_source",
            )
        ]


class ActionRequest(models.Model):
    """An explicit request to execute an action; its decision is not a run status."""

    action = models.OneToOneField("BaseAction", models.CASCADE)
    authority = models.ForeignKey("Policy", models.SET_NULL, null=True)
    status = models.CharField(max_length=20, default="pending")
    error = models.TextField(blank=True)
    decided_at = models.DateTimeField(null=True)


class ActionAuthority(models.Model):
    """One selected decision policy per community/action type, not first-match wins."""

    community = models.ForeignKey("Community", models.CASCADE)
    action_type = models.CharField(max_length=150)
    policy = models.ForeignKey("Policy", models.CASCADE, related_name="authorities")

    class Meta:
        unique_together = ("community", "action_type")


class PolicyRun(models.Model):
    ACTIVE, PAUSED, COMPLETED, CANCELLED, ERROR = (
        "active",
        "paused",
        "completed",
        "cancelled",
        "error",
    )
    STATUS = [(s, s) for s in (ACTIVE, PAUSED, COMPLETED, CANCELLED, ERROR)]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE, related_name="runs")
    revision = models.ForeignKey(PolicyRevision, models.PROTECT)
    trigger_event = models.ForeignKey(PolicyEvent, models.SET_NULL, null=True)
    request = models.ForeignKey(ActionRequest, models.SET_NULL, null=True)
    label = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS, default=ACTIVE, db_index=True
    )
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ended_at = models.DateTimeField(null=True)


class EventSubscription(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE, related_name="subscriptions")
    revision = models.ForeignKey(PolicyRevision, models.CASCADE)
    run = models.ForeignKey(
        PolicyRun, models.CASCADE, null=True, related_name="subscriptions"
    )
    event_type = models.CharField(max_length=150)
    handler = models.CharField(max_length=255)
    conditions = models.JSONField(default=dict)
    # Stable fingerprint prevents duplicate registration for exactly the same owner.
    registration_key = models.CharField(max_length=64)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["event_type", "active"])]
        unique_together = ("policy", "registration_key")


class EventDelivery(models.Model):
    event = models.ForeignKey(PolicyEvent, models.CASCADE, related_name="deliveries")
    subscription = models.ForeignKey(EventSubscription, models.CASCADE)
    status = models.CharField(max_length=20, default="running")
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        unique_together = ("event", "subscription")


class Vote(models.Model):
    """Optional feature instance. One policy run can have any number of votes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE)
    run = models.ForeignKey(PolicyRun, models.CASCADE, null=True, related_name="votes")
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
