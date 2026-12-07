"""Persisted subscriptions with conservative, cheap matching before script execution."""
import hashlib
import json
from types import SimpleNamespace
from django.db.models import Q
from policyengine.models import EventSubscription, SubscriptionFilter

ALIASES = {}


def canonical_type(name):
    if not isinstance(name, str) or not name or len(name) > 150:
        raise ValueError(
            "An event type must be a nonempty string of at most 150 characters"
        )
    return ALIASES.get(name, name)


SCALARS = (str, int, float, bool, type(None))

# One operator per field. Everything here must be decidable from the event
# alone, in constant time, with no I/O -- that is the boundary. Regular
# expressions are deliberately absent: a pathological pattern in a filter is
# evaluated for every event before any capability check, so it is a denial of
# service with no gate in front of it. Numeric comparison, arithmetic and
# cross-field tests are absent for a different reason: each one invites `and`
# and `or` nesting, and then the filter has become a worse Python than the
# handler it was meant to keep small.
#
# Equality, `in` and `not` are case-sensitive, because they compare identity:
# a channel or user id that differs in case is a different thing. The text
# operators come in both forms, and the `i` variants exist because the first
# real use of `prefix` was command routing, where `Pk Ping` should still reach
# the policy. Picking one is better than folding case invisibly.
OPERATORS = ("in", "prefix", "iprefix", "contains", "icontains", "exists", "not")
TEXT_OPERATORS = ("prefix", "iprefix", "contains", "icontains")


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
        if not isinstance(expected, dict):
            if type(expected) not in SCALARS:
                raise ValueError("Filters compare JSON scalar values")
            continue
        if len(expected) != 1 or next(iter(expected)) not in OPERATORS:
            raise ValueError(
                "Use exactly one filter operator per field: "
                + ", ".join(OPERATORS)
            )
        operator, operand = next(iter(expected.items()))
        if operator == "in":
            if not isinstance(operand, list) or len(operand) > 100:
                raise ValueError("{'in': [...]} takes a list of at most 100 values")
            if any(type(v) not in SCALARS for v in operand):
                raise ValueError("Filters compare JSON scalar values")
        elif operator == "not":
            values = operand if isinstance(operand, list) else [operand]
            if len(values) > 100 or any(type(v) not in SCALARS for v in values):
                raise ValueError("{'not': value} takes a scalar or a list of scalars")
        elif operator == "exists":
            if not isinstance(operand, bool):
                raise ValueError("{'exists': true} or {'exists': false}")
        else:  # prefix, iprefix, contains, icontains
            if not isinstance(operand, str) or not 1 <= len(operand) <= 255:
                raise ValueError(
                    f"{{'{operator}': text}} takes 1-255 characters of text"
                )
    json.dumps(conditions, allow_nan=False)
    return conditions


def resolve(event_root, field):
    """Walk a dotted path. Returns (found, value) -- a missing path is not None."""
    value = event_root
    for part in field.split("."):
        if not isinstance(value, dict) or part not in value:
            return False, None
        value = value[part]
    return True, value


def same(value, expected):
    """Type-strict equality, so 1, 1.0, "1" and True never match each other."""
    return type(value) is type(expected) and value == expected


def event_root(event):
    return {
        "data": event.data,
        "actor_id": event.actor_id,
        "mode": event.mode,
        "platform_id": str(event.platform_id) if event.platform_id else None,
    }


def matches(event, conditions):
    """The single source of truth for filter semantics."""
    root = event_root(event)
    for field, expected in conditions.items():
        found, value = resolve(root, field)
        if not isinstance(expected, dict):
            if not found or not same(value, expected):
                return False
            continue
        operator, operand = next(iter(expected.items()))
        if operator == "exists":
            if found is not operand:
                return False
        elif not found:
            # Every other operator needs a value to talk about.
            return False
        elif operator == "in":
            if not any(same(value, v) for v in operand):
                return False
        elif operator == "not":
            values = operand if isinstance(operand, list) else [operand]
            if any(same(value, v) for v in values):
                return False
        elif operator in TEXT_OPERATORS:
            if not isinstance(value, str):
                return False
            subject, operand = (
                (value.casefold(), operand.casefold())
                if operator.startswith("i")
                else (value, operand)
            )
            if operator in ("prefix", "iprefix"):
                if not subject.startswith(operand):
                    return False
            elif operand not in subject:
                return False
    return True


def encode(value):
    """Canonical text for the pruning index; None when it cannot be indexed."""
    text = json.dumps(value, allow_nan=False, sort_keys=True)
    return text if len(text) <= 255 else None


def exact_conditions(conditions):
    """The subset of a filter that is plain equality, so can be indexed."""
    pairs = {}
    for field, expected in conditions.items():
        if isinstance(expected, dict) or len(field) > 160:
            continue
        text = encode(expected)
        if text is not None:
            pairs[field] = text
    return pairs


def event_pairs(event, depth=4):
    """Every (dotted field, encoded value) this event satisfies by equality."""
    pairs = []

    def walk(prefix, mapping, level):
        for key, value in mapping.items():
            if not isinstance(key, str) or not key.isidentifier():
                continue
            field = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                if level < depth:
                    walk(field, value, level + 1)
                continue
            text = encode(value) if type(value) in SCALARS else None
            if text is not None and len(field) <= 160:
                pairs.append((field, text))

    walk("", event_root(event), 1)
    return pairs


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
    # Rebuild the pruning index from scratch: it must never claim a condition
    # the stored filter no longer has.
    row.exact_filters.all().delete()
    SubscriptionFilter.objects.bulk_create(
        [
            SubscriptionFilter(subscription=row, field=field, value=text)
            for field, text in exact_conditions(conditions).items()
        ]
    )
    return str(row.pk)


def candidates(event, policy=None):
    """Subscriptions that could match, pruned in the database first.

    The exclude() below drops any subscription holding an indexed equality the
    event does not satisfy. That is a conservative filter -- matches() still
    decides -- but it is what stops every policy listening to a channel from
    being loaded for every message.
    """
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

    satisfied = Q(pk__in=[])
    for field, text in event_pairs(event):
        satisfied |= Q(field=field, value=text)
    unsatisfied = SubscriptionFilter.objects.filter(
        subscription__policy__community=event.community,
        subscription__event_type__in=[event.event_type, "*"],
    ).exclude(satisfied)
    rows = rows.exclude(exact_filters__in=unsatisfied)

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
