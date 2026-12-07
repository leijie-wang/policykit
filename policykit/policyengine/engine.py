"""Route occurrences to subscriptions. A script chooses whether to start a run."""
import logging
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from policyengine import events, diagnostics
from policyengine.models import (
    Policy,
    PolicyEvent,
    PolicyRun,
    EventDelivery,
    EventSubscription,
    PolicyDiagnostic,
    GovernableAction,
    ExecutedActionTriggerAction,
    WebhookTriggerAction,
)

logger = logging.getLogger(__name__)


class PolicyEngineError(Exception):
    pass


class PolicyDoesNotExist(PolicyEngineError):
    pass


class PolicyIsNotActive(PolicyEngineError):
    pass


def record_event(
    community,
    event_type,
    data,
    *,
    platform=None,
    actor_id="",
    source_id="",
    mode="observed",
    action=None,
    owner_policy=None,
):
    if owner_policy is not None and owner_policy.community_id != community.pk:
        raise PermissionError("Feature event owner belongs to another community")
    fields = dict(
        owner_policy=owner_policy,
        event_type=events.canonical_type(event_type),
        data=data,
        platform=platform,
        actor_id=actor_id or "",
        mode=mode,
        action=action,
    )
    if source_id:
        row, _ = PolicyEvent.objects.get_or_create(
            community=community, source_id=source_id, defaults=fields
        )
        return row
    return PolicyEvent.objects.create(community=community, **fields)


def receive_event(
    community,
    event_type,
    data,
    *,
    platform=None,
    actor_id="",
    source_id="",
    mode="observed",
    adapter=None,
    owner_policy=None,
):
    event = record_event(
        community,
        event_type,
        data,
        platform=platform,
        actor_id=actor_id,
        source_id=source_id,
        mode=mode,
        owner_policy=owner_policy,
    )
    deliver_event(event, adapter=adapter)
    return event


def deliver_event(event, adapter=None, policy=None, raise_errors=False):
    from policyengine.script_runtime import execute_policy_script
    from policyengine.runtime_context import PolicyRuntimeContext

    names = []
    # A subscription the index pruned for one wrong equality never reaches the
    # loop below, so ask for those separately. This is the "why did nothing
    # happen" case, and it is the only reason the engine looks at rejected
    # subscriptions at all.
    if getattr(settings, "POLICYKIT_RECORD_NEAR_MISSES", True):
        for subscription in events.near_misses(event, policy=policy):
            diagnostics.record_near_miss(
                subscription, event, events.failures(event, subscription.conditions)
            )
    # Snapshot: a subscription created by this occurrence begins with the next one.
    for subscription in list(events.candidates(event, policy=policy)):
        unmet = events.failures(event, subscription.conditions)
        if unmet:
            # Not an error -- most subscriptions are meant to ignore most
            # events. Recorded only when it was one condition away, which is
            # the authoring mistake that otherwise looks like silence.
            if getattr(settings, "POLICYKIT_RECORD_NEAR_MISSES", True):
                diagnostics.record_near_miss(subscription, event, unmet)
            continue
        scope = event.data.get("scope", "platform")
        # Governance scope restricts requested operations. A constitutional run
        # can still listen to ordinary Slack replies, buttons, or feature events.
        if event.mode == "requested" and subscription.policy.kind != scope:
            continue
        delivery = None
        try:
            with transaction.atomic():
                owner = Policy.objects.select_for_update().get(
                    pk=subscription.policy_id
                )
                subscription.refresh_from_db()
                if not owner.is_active or not subscription.active:
                    continue
                if subscription.run_id:
                    subscription.run.refresh_from_db()
                    if subscription.run.status != PolicyRun.ACTIVE:
                        continue
                delivery, created = EventDelivery.objects.get_or_create(
                    event=event, subscription=subscription
                )
                if not created:
                    continue
                request = subscription.run.request if subscription.run_id else None
                if event.mode == "requested" and event.action_id:
                    from policyengine.models import ActionRequest

                    request = ActionRequest.objects.filter(
                        action_id=event.action_id
                    ).first()
                ctx = PolicyRuntimeContext(
                    owner,
                    platform=adapter,
                    revision=subscription.revision,
                    run=subscription.run,
                    event=event,
                    request=request,
                )
                # Commit the claim even if script state rolls back on failure.
                clock = diagnostics.timed()
                try:
                    with transaction.atomic(), clock:
                        execute_policy_script(
                            subscription.revision.script_code,
                            subscription.handler,
                            events.public_event(event),
                            ctx,
                        )
                except Exception as exc:
                    delivery.status = "error"
                    delivery.error = diagnostics.describe(exc)
                    # Written before anything else can go wrong, and outside
                    # the rolled-back script transaction, so the reason for
                    # the failure survives the failure.
                    diagnostics.record(
                        owner,
                        PolicyDiagnostic.EVENT,
                        status=PolicyDiagnostic.ERROR,
                        handler=subscription.handler,
                        revision=subscription.revision,
                        run=subscription.run,
                        event=event,
                        exc=exc,
                        script_code=subscription.revision.script_code,
                        duration_ms=clock.ms,
                        detail={"event_type": event.event_type, "mode": event.mode},
                    )
                    if subscription.run_id:
                        PolicyRun.objects.filter(pk=subscription.run_id).update(
                            status="error", error=delivery.error
                        )
                    ctx.log(delivery.error, "error")
                    if (
                        request
                        and request.authority_id == owner.pk
                        and request.status == "pending"
                    ):
                        request.error = delivery.error
                        request.save(update_fields=["error"])
                else:
                    delivery.status = "completed"
                    diagnostics.record(
                        owner,
                        PolicyDiagnostic.EVENT,
                        status=PolicyDiagnostic.OK,
                        handler=subscription.handler,
                        revision=subscription.revision,
                        run=subscription.run,
                        event=event,
                        duration_ms=clock.ms,
                        detail={"event_type": event.event_type, "mode": event.mode},
                    )
                delivery.finished_at = timezone.now()
                delivery.save(update_fields=["status", "error", "finished_at"])
                names.append(subscription.handler)
            if delivery.status == "error":
                logger.error("Policy delivery %s: %s", delivery.pk, delivery.error)
                if raise_errors:
                    raise PolicyEngineError(delivery.error)
        except PolicyEngineError:
            raise
    return names


def evaluate_action(action):
    """Compatibility entry for integrations and governed UI actions, not an evaluation loop."""
    from policyengine.script_runtime import action_to_event
    from policyengine.operations import request_for

    executed = isinstance(action, ExecutedActionTriggerAction)
    source = action.action if executed else action
    if not action.pk:
        if isinstance(action, GovernableAction):
            action.save(evaluate_action=False)
        else:
            action.save()
    observed = isinstance(source, WebhookTriggerAction) or getattr(
        source, "community_origin", False
    )
    mode = "executed" if executed else "observed" if observed else "requested"
    request = request_for(source) if mode == "requested" else None
    data = action_to_event(source)
    data.data["scope"] = "constitution" if source.kind == "constitution" else "platform"
    event = record_event(
        source.community.community,
        data.type,
        data.data,
        platform=source.community,
        actor_id=data.actor_id,
        source_id=f"action:{action.pk}:{mode}",
        mode=mode,
        action=source,
    )
    deliver_event(event)
    if request:
        request.refresh_from_db()
        return request
    return event


def get_eligible_policies(action):
    from policyengine.script_runtime import action_to_event

    wrapped = action_to_event(action)
    return Policy.objects.filter(
        community=action.community.community,
        is_active=True,
        initialized=True,
        subscriptions__active=True,
        subscriptions__event_type__in=[events.canonical_type(wrapped.type), "*"],
    ).distinct()
