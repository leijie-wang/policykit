from django.db import models


class PolicyAuthoringState(models.Model):
    policy = models.OneToOneField("policyengine.BasePolicy", on_delete=models.CASCADE,
                                  related_name="authoring_state")
    data = models.JSONField(default=dict)


class DemoEvent(models.Model):
    community = models.ForeignKey("policyengine.Community", on_delete=models.CASCADE)
    policy = models.ForeignKey(
        "policyengine.GeneratedPolicy", on_delete=models.SET_NULL, null=True
    )
    proposal = models.ForeignKey(
        "policyengine.Proposal", on_delete=models.SET_NULL, null=True
    )
    event = models.JSONField(default=dict)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
