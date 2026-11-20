"""Historical table mappings only; no execution, decision, or voting helpers.

Names and database tables are retained for existing rows and migration history.
New workflows use PolicyRun and the optional features.models.Vote/Ballot pair.
These records are deliberately absent from policyengine.models and script APIs.
"""
from django.db import models


class HistoricalQuerySet(models.QuerySet):
    def _reject_write(self, *args, **kwargs):
        raise RuntimeError("Historical policy records are read-only")

    update = delete = bulk_create = bulk_update = _reject_write


class HistoricalRecord(models.Model):
    objects = HistoricalQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        raise RuntimeError("Historical policy records are read-only")

    def delete(self, *args, **kwargs):
        raise RuntimeError("Historical policy records are read-only")


class DataStore(HistoricalRecord):
    data_store = models.TextField()


class Proposal(HistoricalRecord):
    STATUS = [
        ("proposed", "proposed"),
        ("failed", "failed"),
        ("passed", "passed"),
        ("cancelled", "cancelled"),
        ("error", "error"),
    ]
    proposal_time = models.DateTimeField(auto_now_add=True)
    status = models.CharField(choices=STATUS, max_length=10)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    evaluation_error = models.TextField(blank=True, default="")
    policy = models.ForeignKey(
        "policyengine.Policy", models.SET_NULL, editable=False, blank=True, null=True
    )
    action = models.ForeignKey(
        "policyengine.BaseAction", models.CASCADE, editable=False
    )
    data = models.OneToOneField(DataStore, models.CASCADE, null=True, blank=True)
    vote_post_id = models.CharField(max_length=300, blank=True)
    governance_process = models.ForeignKey(
        "core.GovernanceProcess", models.SET_NULL, blank=True, null=True
    )


class UserVote(HistoricalRecord):
    user = models.ForeignKey("policyengine.CommunityUser", models.CASCADE)
    proposal = models.ForeignKey(Proposal, models.CASCADE)
    vote_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class SelectVote(UserVote):
    candidate = models.CharField(max_length=100)
    option = models.CharField(max_length=100)


class BooleanVote(UserVote):
    boolean_value = models.BooleanField(
        null=True, choices=((True, "Yes"), (False, "No")), default=True
    )


class ChoiceVote(UserVote):
    value = models.CharField(max_length=100)


class NumberVote(UserVote):
    number_value = models.IntegerField(null=True)
