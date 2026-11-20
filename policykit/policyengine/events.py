"""Persisted subscriptions with conservative, cheap matching before script execution."""
import hashlib
import json
from types import SimpleNamespace
from django.db.models import Q
from policyengine.models import EventSubscription

ALIASES = {}


def canonical_type(name):
    if not isinstance(name, str) or not name or len(name) > 150:
        raise ValueError(
            "An event type must be a nonempty string of at most 150 characters"
        )
    return ALIASES.get(name, name)


def validate_conditions(conditions):
    if not isinstance(conditions, dict) or len(conditions) > 20:
        raise ValueError("where must be an object with at most 20 conditions")
    for field, expected in conditions.items():
        if (
            not isinstance(field, str)
            or field not in ("actor_id", "mode", "platform_id")
            and not field.startswith("data.")
        ):
            raise ValueError(
                "Filter fields are actor_id, mode, platform_id, or data.<field>"
            )
        if any(
            not part.isidentifier() or part.startswith("_") for part in field.split(".")
        ):
            raise ValueError("Invalid filter field")
        values = expected
        if isinstance(expected, dict):
            if (
                set(expected) != {"in"}
                or not isinstance(expected["in"], list)
                or len(expected["in"]) > 100
            ):
                raise ValueError("The only filter operator is {'in': [values]}")
            values = expected["in"]
        else:
            values = [expected]
        if any(type(v) not in (str, int, float, bool, type(None)) for v in values):
            raise ValueError("Filters compare JSON scalar values")
    json.dumps(conditions, allow_nan=False)
    return conditions


def matches(event, conditions):
    root = {
        "data": event.data,
        "actor_id": event.actor_id,
        "mode": event.mode,
        "platform_id": str(event.platform_id) if event.platform_id else None,
    }
    for field, expected in conditions.items():
        value = root
        for part in field.split("."):
            if not isinstance(value, dict) or part not in value:
                return False
            value = value[part]
        if isinstance(expected, dict):
            if not any(type(value) is type(v) and value == v for v in expected["in"]):
                return False
        elif type(value) is not type(expected) or value != expected:
            return False
    return True


def register(policy, revision, run, event_type, handler, where=None):
    event_type = canonical_type(event_type)
    conditions = validate_conditions({} if where is None else where)
    key = hashlib.sha256(
        json.dumps(
            [
                revision.pk,
                str(run.pk) if run else None,
                event_type,
                handler,
                conditions,
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    row, _ = EventSubscription.objects.update_or_create(
        policy=policy,
        registration_key=key,
        defaults={
            "revision": revision,
            "run": run,
            "event_type": event_type,
            "handler": handler,
            "conditions": conditions,
            "active": True,
        },
    )
    return str(row.pk)


def candidates(event, policy=None):
    rows = EventSubscription.objects.filter(
        policy__community=event.community,
        policy__is_active=True,
        policy__initialized=True,
        active=True,
        event_type__in=[event.event_type, "*"],
    ).filter(Q(run__isnull=True) | Q(run__status="active"))
    if event.owner_policy_id:
        rows = rows.filter(policy_id=event.owner_policy_id)
    if policy:
        rows = rows.filter(policy=policy)
    return rows.select_related("policy", "revision", "run", "run__request").order_by(
        "created_at", "pk"
    )


def public_event(event):
    from policyengine.state import json_copy

    # Fresh JSON for each delivery; there is deliberately no .action ORM handle.
    return SimpleNamespace(
        id=str(event.pk),
        type=event.event_type,
        data=json_copy(event.data),
        actor_id=event.actor_id,
        timestamp=event.data.get("timestamp"),
        mode=event.mode,
        platform_id=str(event.platform_id) if event.platform_id else None,
    )
