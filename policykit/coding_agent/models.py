import uuid

from django.db import models


class AgentRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey("policyengine.Community", on_delete=models.CASCADE)
    creator = models.ForeignKey(
        "policyengine.CommunityUser", on_delete=models.SET_NULL, null=True
    )
    mode = models.CharField(max_length=20)
    policy_text = models.TextField()
    status = models.CharField(max_length=20, default="queued")
    result = models.JSONField(default=dict)
    script_code = models.TextField(blank=True, default="")
    scenarios = models.JSONField(default=list)
    started_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Preserve the existing table and run history when moving Django apps.
        db_table = "webapi_agentrun"
