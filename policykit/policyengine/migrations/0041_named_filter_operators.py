"""Rename the filter operators stored in subscriptions.

`in` meant membership in a list, but in Python `in` means substring on
strings, so it read as a second `contains`. `not` read as boolean negation.
`iprefix`/`icontains` carried grep's `i`. Each is now the predicate in words.

Subscriptions are rebuilt on every install, so this only matters for a
deployment whose policies are not reinstalled immediately -- and for those,
leaving the old names in place would be worse than renaming them: an operator
the engine does not recognise now fails its condition instead of passing it.
"""
from django.db import migrations

RENAMED = {
    "in": "one_of",
    "not": "is_not",
    "prefix": "starts_with",
    "iprefix": "starts_with_any_case",
    "icontains": "contains_any_case",
}


def rename(conditions, mapping):
    out = {}
    for field, expected in (conditions or {}).items():
        if isinstance(expected, dict) and len(expected) == 1:
            operator, operand = next(iter(expected.items()))
            out[field] = {mapping.get(operator, operator): operand}
        else:
            out[field] = expected
    return out


def forwards(apps, schema_editor):
    walk(apps, RENAMED)


def backwards(apps, schema_editor):
    walk(apps, {new: old for old, new in RENAMED.items()})


def walk(apps, mapping):
    EventSubscription = apps.get_model("policyengine", "EventSubscription")
    for row in EventSubscription.objects.exclude(conditions={}).iterator():
        renamed = rename(row.conditions, mapping)
        if renamed != row.conditions:
            row.conditions = renamed
            row.save(update_fields=["conditions"])


class Migration(migrations.Migration):

    dependencies = [("policyengine", "0040_ballot_format")]

    operations = [migrations.RunPython(forwards, backwards)]
