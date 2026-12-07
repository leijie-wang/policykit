"""Capability-scoped state; no ORM objects or historical-run queries escape."""
import json
from types import MappingProxyType
from django.db import transaction
from policyengine.models import Policy, StateEntry


def json_copy(value):
    return json.loads(json.dumps(value, allow_nan=False))


def readonly(value):
    if isinstance(value, dict):
        return MappingProxyType({k: readonly(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(readonly(v) for v in value)
    return value


class StateStore:
    def __init__(self, policy, run=None, namespace="script", require=None):
        self._policy_id = policy.pk
        self._run_id = run.pk if run else None
        self._namespace = namespace
        self._require = require or (lambda capability: None)

    def _rows(self, operation):
        self._require(f"state.{'run' if self._run_id else 'policy'}.{operation}")
        return StateEntry.objects.filter(
            policy_id=self._policy_id, run_id=self._run_id, namespace=self._namespace
        )

    def _key(self, key):
        if not isinstance(key, str) or not key or len(key) > 255:
            raise ValueError(
                "State keys must be nonempty strings of at most 255 characters"
            )
        return key

    def get(self, key, default=None):
        """Read one key. Returns a copy, so changing it changes nothing stored."""
        row = self._rows("read").filter(key=self._key(key)).first()
        return json_copy(row.value) if row else default

    @transaction.atomic
    def set(self, key, value):
        """Store one JSON value under `key`, replacing whatever was there."""
        rows = self._rows("write")
        Policy.objects.select_for_update().get(pk=self._policy_id)
        rows.update_or_create(
            policy_id=self._policy_id,
            run_id=self._run_id,
            namespace=self._namespace,
            key=self._key(key),
            defaults={"value": json_copy(value)},
        )
        return value

    @transaction.atomic
    def increment(self, key, amount=1):
        """Atomically add a number, including when the key does not yet exist."""
        Policy.objects.select_for_update().get(pk=self._policy_id)
        value = self.get(key, 0)
        if type(value) not in (int, float) or type(amount) not in (int, float):
            raise ValueError("increment requires numbers")
        return self.set(key, value + amount)

    @transaction.atomic
    def update(self, key, field, value):
        """Set one field of a dict-valued key, reading and writing under one lock.

        Without this, a policy that keeps "a record per member" in one entry
        has to read the dict, change it and write it back, and two reports
        arriving together lose one of the two writes. The alternative shape --
        one state key per member -- avoids the race but spreads one concept
        over as many keys as the community has members.
        """
        Policy.objects.select_for_update().get(pk=self._policy_id)
        current = self.get(key, {})
        if not isinstance(current, dict):
            raise ValueError(f"State key '{key}' does not hold an object")
        current[self._key(field)] = json_copy(value)
        self.set(key, current)
        return current[field]

    @transaction.atomic
    def append(self, key, value, field=None, limit=None):
        """Add one entry to a list, under the same lock as the read.

        `field` appends to the list at one field of a dict-valued key, which
        is the "history per member" shape; `limit` keeps only the most recent
        entries, because a per-member history that is never trimmed is an
        unbounded row in the database.

        Returns how many entries are now STORED, which is not the same as how
        many were ever appended once `limit` is in play. The stored number is
        the one a policy can act on.
        """
        Policy.objects.select_for_update().get(pk=self._policy_id)
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("limit must be a positive whole number")
        if field is None:
            entries = self.get(key, [])
            if not isinstance(entries, list):
                raise ValueError(f"State key '{key}' does not hold a list")
            entries.append(json_copy(value))
            kept = entries[-limit:] if limit else entries
            self.set(key, kept)
            return len(kept)
        current = self.get(key, {})
        if not isinstance(current, dict):
            raise ValueError(f"State key '{key}' does not hold an object")
        entries = current.get(self._key(field), [])
        if not isinstance(entries, list):
            raise ValueError(f"State key '{key}.{field}' does not hold a list")
        entries.append(json_copy(value))
        current[field] = entries[-limit:] if limit else entries
        self.set(key, current)
        return len(current[field])

    @transaction.atomic
    def setdefault(self, key, default=None):
        """Read `key`, or store and return `default` if it is not set yet."""
        Policy.objects.select_for_update().get(pk=self._policy_id)
        if key in self:
            return self.get(key)
        return self.set(key, default)

    @transaction.atomic
    def remove(self, key):
        """Delete one key. Deleting what is not there is not an error."""
        Policy.objects.select_for_update().get(pk=self._policy_id)
        self._rows("write").filter(key=self._key(key)).delete()

    def namespace(self, name):
        """An isolated subspace inside this owner's script state."""
        if not isinstance(name, str) or not name.isidentifier() or len(name) > 50:
            raise ValueError("Use a namespace identifier of at most 50 characters")
        child = object.__new__(StateStore)
        child.__dict__.update(self.__dict__, _namespace=f"script:{name}")
        return child

    def keys(self):
        """Every key in this scope. There is no way to reach another owner's."""
        return list(self._rows("read").values_list("key", flat=True))

    def __getitem__(self, key):
        return self.get(key)

    def __setitem__(self, key, value):
        self.set(key, value)

    def __contains__(self, key):
        return self._rows("read").filter(key=self._key(key)).exists()
