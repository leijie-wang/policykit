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
        "platform.create_channel",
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


class SubscriptionFilter(models.Model):
    """One exact-equality condition, denormalised so the database can prune.

    Matching a subscription is the inverse of a normal query: the row holds the
    PREDICATE and the event supplies the value. Without this table, every
    active subscription for an event type is loaded and tested in Python, so a
    channel with N listening policies pays N rows per message.

    Only exact equality lands here, because that is the identity routing case
    (channel_id, thread_id, vote_id) and the one with high cardinality. Richer
    operators stay in events.matches(), which runs second on an already small
    set. This table is therefore only ever allowed to be CONSERVATIVE: it may
    leave in a subscription that matches() will reject, never take out one that
    matches() would have accepted.

    Values are stored as canonical JSON text so that 1, "1", 1.0 and true stay
    distinct, matching the type-strict comparison in matches().
    """

    subscription = models.ForeignKey(
        EventSubscription, models.CASCADE, related_name="exact_filters"
    )
    field = models.CharField(max_length=160)
    value = models.CharField(max_length=255)

    class Meta:
        indexes = [models.Index(fields=["field", "value"])]
        unique_together = ("subscription", "field")


class EventDelivery(models.Model):
    event = models.ForeignKey(PolicyEvent, models.CASCADE, related_name="deliveries")
    subscription = models.ForeignKey(EventSubscription, models.CASCADE)
    status = models.CharField(max_length=20, default="running")
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        unique_together = ("event", "subscription")


class PolicyDiagnostic(models.Model):
    """One automatic record of the engine trying to run script code.

    The engine writes these, not the script. A policy author who logs nothing
    still gets, for every handler call: which revision ran, which handler,
    what triggered it, how long it took, and -- when it raised -- a traceback
    narrowed to the policy's own lines with the source text of each one.

    This exists so a failure is *readable*, not so failures are prevented. The
    coding agent that wrote the script is expected to get things wrong on the
    first attempt; what it needs is the same information a developer would
    read off a stack trace, available through a query rather than by tailing a
    log file on the server.

    SKIPPED rows are the other half: a subscription the database kept as a
    candidate but whose conditions the event missed by exactly one field. That
    is the single most common authoring mistake (a filter that is one key, one
    prefix or one type away from the payload) and the one a bare "nothing
    happened" tells you least about.
    """

    OK, ERROR, SKIPPED = "ok", "error", "skipped"
    EVENT, CALLBACK, INSTALL, MATCH = "event", "callback", "install", "match"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey("Policy", models.CASCADE, related_name="diagnostics")
    revision = models.ForeignKey(PolicyRevision, models.SET_NULL, null=True)
    run = models.ForeignKey(PolicyRun, models.SET_NULL, null=True, related_name="diagnostics")
    event = models.ForeignKey(PolicyEvent, models.SET_NULL, null=True)
    phase = models.CharField(max_length=20)
    handler = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20)
    error = models.TextField(blank=True)
    # Traceback frames from the policy script only; the engine's own frames are
    # noise to whoever has to fix the script.
    traceback = models.TextField(blank=True)
    # [{"line": 42, "text": "ctx.post_message(...)", "function": "on_message"}]
    source = models.JSONField(default=list)
    duration_ms = models.PositiveIntegerField(null=True)
    detail = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=["policy", "-created_at"]),
            models.Index(fields=["status", "-created_at"]),
        ]
