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
# Every operator is named as the predicate it is, in words, because a filter
# is the one part of a policy that a reader cannot step through. `one_of` was
# `in`, which in Python means substring on strings and so read as a second
# `contains`; `is_not` was `not`, which read as boolean negation of something;
# and the case-insensitive pair was `iprefix`/`icontains`, where the `i` is
# grep's convention and nobody else's.
#
# Equality, `one_of` and `is_not` are case-sensitive, because they compare
# identity: a channel or user id that differs in case is a different thing.
# Text matching comes in both forms rather than folding case invisibly, since
# the first real use was command routing, where `Pk Ping` should still reach
# the policy but a channel id should never match loosely.
OPERATORS = (
    "one_of",
    "is_not",
    "starts_with",
    "starts_with_any_case",
    "contains",
    "contains_any_case",
    "exists",
)
TEXT_OPERATORS = (
    "starts_with",
    "starts_with_any_case",
    "contains",
    "contains_any_case",
)
ANY_CASE = ("starts_with_any_case", "contains_any_case")
FROM_THE_START = ("starts_with", "starts_with_any_case")


# `author` is derived rather than carried on the row (see author_of), but it
# filters and indexes exactly like a stored field.
TOP_LEVEL_FIELDS = ("author", "actor_id", "mode", "platform_id")


def validate_conditions(conditions):
    if not isinstance(conditions, dict) or len(conditions) > 20:
        raise ValueError("where must be an object with at most 20 conditions")
    for field, expected in conditions.items():
        if (
            not isinstance(field, str)
            or field not in TOP_LEVEL_FIELDS
            and not field.startswith("data.")
        ):
            raise ValueError(unknown_field(field))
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
        if operator == "one_of":
            if not isinstance(operand, list) or len(operand) > 100:
                raise ValueError("{'one_of': [...]} takes a list of at most 100 values")
            if any(type(v) not in SCALARS for v in operand):
                raise ValueError("Filters compare JSON scalar values")
        elif operator == "is_not":
            values = operand if isinstance(operand, list) else [operand]
            if len(values) > 100 or any(type(v) not in SCALARS for v in values):
                raise ValueError("{'is_not': value} takes a scalar or a list of scalars")
        elif operator == "exists":
            if not isinstance(operand, bool):
                raise ValueError("{'exists': true} or {'exists': false}")
        else:  # the text operators
            if not isinstance(operand, str) or not 1 <= len(operand) <= 255:
                raise ValueError(
                    f"{{'{operator}': text}} takes 1-255 characters of text"
                )
    json.dumps(conditions, allow_nan=False)
    return conditions


def unknown_field(field):
    """Name the rule, then guess what the author meant.

    Writing "channel_id" for "data.channel_id" is the one mistake the split
    between the engine's fields and the platform's invites, so the error that
    catches it should also fix it.
    """
    guess = ""
    if isinstance(field, str) and not field.startswith("data."):
        guess = f" Did you mean 'data.{field}'?"
    return (
        "A filter field is a path on the event your handler receives: "
        f"{', '.join(TOP_LEVEL_FIELDS)} are the engine's own, and data.<field> "
        f"is this event type's platform payload (event.data[...]).{guess}"
    )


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


def author_of(event):
    """Who produced this occurrence: "member", "bot" or "system".

    This is one field standing in for the pair of conditions every policy
    used to need -- {"data.bot_id": {"exists": False}} and
    {"actor_id": {"not": ""}} -- neither of which says what it is for. The
    first is Slack trivia (Slack sets bot_id only on bot messages); the
    second is "somebody identifiable did this". Getting either wrong means a
    policy that answers its own messages, which is an infinite loop.

    Three values, exhaustive:
      "member"  an identified community member did this
      "bot"     a bot or app did it, including this policy's own output
      "system"  nobody did it -- a channel join, a topic change, platform noise

    It is plain equality, so the database prunes on it, which the `exists`
    form could not do.
    """
    if event.data.get("is_bot"):
        return "bot"
    return "member" if event.actor_id else "system"


def event_root(event):
    return {
        "data": event.data,
        "actor_id": event.actor_id,
        "author": author_of(event),
        "mode": event.mode,
        "platform_id": str(event.platform_id) if event.platform_id else None,
    }


def matches(event, conditions):
    """The single source of truth for filter semantics."""
    # One failed field is enough to reject, so stop there: routing runs on
    # every occurrence and must not pay for an explanation nobody reads.
    return not failures(event, conditions, limit=1)


def failures(event, conditions, limit=None):
    """Every condition the event does not satisfy, as readable reports.

    `matches` is this function asking for the first failure. Diagnostics is
    this function asking for all of them, so that "the policy did not run"
    can be answered with the field, the operator, what the filter wanted and
    what the event actually carried.
    """
    root = event_root(event)
    found_failures = []

    def reject(field, operator, expected, found, value):
        found_failures.append(
            {
                "field": field,
                "operator": operator,
                "expected": expected,
                "actual": value if found else None,
                "present": found,
            }
        )
        return limit is not None and len(found_failures) >= limit

    for field, expected in conditions.items():
        found, value = resolve(root, field)
        if not isinstance(expected, dict):
            if (not found or not same(value, expected)) and reject(
                field, "equals", expected, found, value
            ):
                break
            continue
        operator, operand = next(iter(expected.items()))
        if operator == "exists":
            if found is not operand and reject(
                field, operator, operand, found, value
            ):
                break
        elif not found:
            # Every other operator needs a value to talk about.
            if reject(field, operator, operand, found, value):
                break
        elif operator == "one_of":
            if not any(same(value, v) for v in operand) and reject(
                field, operator, operand, found, value
            ):
                break
        elif operator == "is_not":
            values = operand if isinstance(operand, list) else [operand]
            if any(same(value, v) for v in values) and reject(
                field, operator, operand, found, value
            ):
                break
        elif operator in TEXT_OPERATORS:
            if not isinstance(value, str):
                if reject(field, operator, operand, found, value):
                    break
                continue
            subject, wanted = (
                (value.casefold(), operand.casefold())
                if operator in ANY_CASE
                else (value, operand)
            )
            ok = (
                subject.startswith(wanted)
                if operator in FROM_THE_START
                else wanted in subject
            )
            if not ok and reject(field, operator, operand, found, value):
                break
        elif reject(field, operator, operand, found, value):
            # An operator this version does not know fails the condition
            # rather than passing it. validate_conditions guards registration,
            # so this is for stored JSON written by an older engine: a filter
            # nobody can evaluate must not become a filter that matches
            # everything.
            break
    return found_failures


def encode(value):
    """Canonical text for the pruning index; None when it cannot be indexed."""
    text = json.dumps(value, allow_nan=False, sort_keys=True)
    return text if len(text) <= 255 else None


# How deep event_pairs walks an event, and therefore the deepest path the index
# can represent. The two must agree: see exact_conditions.
INDEX_DEPTH = 4


def exact_conditions(conditions):
    """The subset of a filter that is plain equality, so can be indexed.

    The index may only ever rule a subscription OUT when it genuinely cannot
    match -- candidates() excludes on these rows, and an exclusion is final.
    So a condition is indexable only if event_pairs could produce the matching
    pair for an event that satisfies it. event_pairs stops at INDEX_DEPTH, so a
    deeper path must NOT be indexed: indexing it made every event look
    unsatisfying and the subscription was pruned away, dropping events that
    failures() would have matched -- silently, which is the worst way to be
    wrong. An unindexed condition costs one extra row in the candidate set and
    is then decided properly by failures().
    """
    pairs = {}
    for field, expected in conditions.items():
        if isinstance(expected, dict) or len(field) > 160:
            continue
        if len(field.split(".")) > INDEX_DEPTH:
            continue
        text = encode(expected)
        if text is not None:
            pairs[field] = text
    return pairs


def event_pairs(event, depth=INDEX_DEPTH):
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


def retire(subscriptions):
    """Stop these listeners and drop their pruning rows. One doorway, three callers.

    A filter row exists only so the database can skip a subscription that
    cannot match. A retired subscription cannot match anything, so its rows
    are pure weight on every event -- and because an install retires a whole
    generation of subscriptions at once, keeping them means the set scanned
    grows forever while the set it prunes does not.

    Doing it here rather than at each of the three call sites (install, a run
    ending, ctx.off) is the difference between one place to get this right and
    three places to forget it. Returns the number of subscriptions retired.
    """
    SubscriptionFilter.objects.filter(subscription__in=subscriptions).delete()
    return subscriptions.update(active=False)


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

    rows = rows.exclude(exact_filters__in=unsatisfied_filters(event))

    return rows.select_related("policy", "revision", "run", "run__request").order_by(
        "created_at", "pk"
    )


def unsatisfied_filters(event):
    """Indexed equalities this event does not satisfy, as a queryset."""
    satisfied = Q(pk__in=[])
    for field, text in event_pairs(event):
        satisfied |= Q(field=field, value=text)
    return SubscriptionFilter.objects.filter(
        # Retired subscriptions keep their filter rows, and every reinstall
        # retires another generation of them, so without this the set scanned
        # here grows forever while the set it prunes does not: on the live
        # workspace it was 146 rows for 14 that could still match anything.
        subscription__active=True,
        subscription__policy__community=event.community,
        subscription__event_type__in=[event.event_type, "*"],
    ).exclude(satisfied)


def near_misses(event, policy=None):
    """Subscriptions the index pruned for exactly one wrong indexed equality.

    Pruning in SQL is what keeps routing cheap, but it also makes the most
    ordinary authoring mistake invisible: a channel id, a vote id or a text
    value that is one character or one type away from the payload never
    becomes a candidate, so nothing in the delivery path ever sees it. This
    asks the same pruning data the opposite question -- which subscriptions
    were one condition short -- and costs one grouped query per occurrence.

    Several wrong equalities means a subscription for somewhere else entirely,
    which is not a mistake and is not reported.
    """
    from django.db.models import Count

    missed = (
        unsatisfied_filters(event)
        .values("subscription_id")
        .annotate(wrong=Count("pk"))
        .filter(wrong=1)
        .values_list("subscription_id", flat=True)
    )
    rows = EventSubscription.objects.filter(
        pk__in=list(missed),
        policy__community=event.community,
        policy__is_active=True,
        policy__initialized=True,
        active=True,
        event_type__in=[event.event_type, "*"],
    ).filter(Q(run__isnull=True) | Q(run__status="active"))
    if policy:
        rows = rows.filter(policy=policy)
    return rows.select_related("policy", "revision", "run")


def public_event(event):
    from policyengine.state import json_copy

    # Fresh JSON for each delivery; there is deliberately no .action ORM handle.
    return SimpleNamespace(
        id=str(event.pk),
        type=event.event_type,
        data=json_copy(event.data),
        actor_id=event.actor_id,
        # The same value a `where` filter sees, so a handler can re-check what
        # the filter routed on without reaching for platform fields.
        author=author_of(event),
        timestamp=event.data.get("timestamp"),
        mode=event.mode,
        platform_id=str(event.platform_id) if event.platform_id else None,
    )
