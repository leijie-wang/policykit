"""Deliver community events to script policies once; callbacks drive later decisions."""
import logging
from types import SimpleNamespace

from django.db.models import Q
from django.utils import timezone

from policyengine import script_runtime

logger = logging.getLogger(__name__)
db_logger = logging.getLogger("db")


class PolicyEngineError(Exception):
    """A policy cannot receive this event."""


class PolicyDoesNotExist(PolicyEngineError):
    pass


class PolicyIsNotActive(PolicyEngineError):
    pass


def get_eligible_policies(action):
    from policyengine.models import ExecutedActionTriggerAction

    source = (
        action.action if isinstance(action, ExecutedActionTriggerAction) else action
    )
    event = script_runtime.action_to_event(source)
    policies = (
        action.community.community.get_policies()
        .filter(
            Q(action_types=None) | Q(action_types__codename=source.action_type),
            kind=action.kind,
            initialized=True,
        )
        .distinct()
    )
    ids = [
        p.pk
        for p in policies
        if p.handler_registry.get(event.type) or p.handler_registry.get("*")
    ]
    return policies.filter(pk__in=ids).order_by("pk")


def evaluate_action(action):
    from policyengine.models import Proposal, PolicyActionKind

    policies = get_eligible_policies(action)
    if not policies.exists():
        if action.kind != PolicyActionKind.TRIGGER:
            raise PolicyEngineError(f"No installed policy handles '{action}'")
        return []
    if not action.pk:
        action.save()
    proposals = []
    for policy in policies:
        proposal = Proposal.objects.create(
            policy=policy, action=action, status=Proposal.PROPOSED
        )
        try:
            evaluate_proposal(proposal)
        except Exception:
            # Preserve errors for inspection; one bad script does not stop other policies.
            logger.exception(
                "Policy %s could not handle action %s", policy.pk, action.pk
            )
        proposals.append(proposal)
    if action.kind == PolicyActionKind.TRIGGER:
        return proposals
    return next((p for p in proposals if p.status == Proposal.PASSED), proposals[0])


def evaluate_proposal(proposal):
    """Claim and deliver the original event at most once, including concurrent calls."""
    from policyengine.models import Proposal

    if not proposal.policy:
        raise PolicyDoesNotExist("The policy has been removed")
    if not proposal.policy.is_active or not proposal.policy.initialized:
        raise PolicyIsNotActive("The policy is inactive or has not been installed")
    if not Proposal.objects.filter(
        pk=proposal.pk, dispatched_at__isnull=True, status=Proposal.PROPOSED
    ).update(dispatched_at=timezone.now()):
        proposal.refresh_from_db()
        return False
    log = logging.LoggerAdapter(
        db_logger, {"community": proposal.policy.community, "proposal": proposal}
    )
    try:
        script_runtime.dispatch_event(
            proposal.policy,
            script_runtime.action_to_event(proposal.action),
            proposal=proposal,
            evaluation_context=SimpleNamespace(logger=log),
        )
    except Exception as exc:
        proposal.status = Proposal.ERROR
        proposal.evaluation_error = f"{type(exc).__name__}: {exc}"
        proposal.save(update_fields=["status", "evaluation_error"])
        log.error(proposal.evaluation_error)
        raise
    return True
