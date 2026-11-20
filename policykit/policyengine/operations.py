"""Explicit authority for governed requests; observations have no implicit verdict."""
from django.db import transaction
from django.utils import timezone
from policyengine.models import (
    ActionRequest,
    ActionAuthority,
    ExecutedActionTriggerAction,
)


def request_for(action):
    qualified = f"{action._meta.app_label}.{action.action_type}"
    authority = ActionAuthority.objects.filter(
        community=action.community.community, action_type=qualified
    ).first()
    if authority is None:
        authority = ActionAuthority.objects.filter(
            community=action.community.community, action_type=f"{action.kind}.*"
        ).first()
    if (
        authority is not None
        and authority.policy.community_id != action.community.community_id
    ):
        raise PermissionError(
            "The configured authority belongs to a different community"
        )
    row, _ = ActionRequest.objects.get_or_create(
        action=action,
        defaults={
            "authority": authority.policy if authority else None,
            "error": ""
            if authority
            else f"No decision authority configured for {qualified}",
        },
    )
    return row


@transaction.atomic
def decide_request(ctx, approved):
    ctx._effect("governance.decide")
    request = ActionRequest.objects.select_for_update().get(pk=ctx._request.pk)
    if (
        request.authority_id != ctx._policy.pk
        or request.action.community.community_id != ctx._policy.community_id
    ):
        raise PermissionError("This policy is not the request's decision authority")
    if request.status != "pending":
        return request.status
    request.status = "executing" if approved else "rejected"
    request.decided_at = timezone.now()
    request.save(update_fields=["status", "decided_at"])
    if approved:
        request.action.execute()
        request.status = "approved"
        request.save(update_fields=["status"])
        ExecutedActionTriggerAction.from_action(request.action).evaluate()
    return request.status
