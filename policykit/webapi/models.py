import uuid

from django.db import models


class AgentRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey("policyengine.Community", on_delete=models.CASCADE)
    creator = models.ForeignKey("policyengine.CommunityUser", on_delete=models.SET_NULL, null=True)
    upstream_id = models.UUIDField(null=True)
    mode = models.CharField(max_length=20)
    policy_text = models.TextField()
    status = models.CharField(max_length=20, default="queued")
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class DemoEvent(models.Model):
    community = models.ForeignKey("policyengine.Community", on_delete=models.CASCADE)
    policy = models.ForeignKey("policyengine.GeneratedPolicy", on_delete=models.SET_NULL, null=True)
    proposal = models.ForeignKey("policyengine.Proposal", on_delete=models.SET_NULL, null=True)
    event = models.JSONField(default=dict)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
