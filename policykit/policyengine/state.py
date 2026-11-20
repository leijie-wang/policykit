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
        row = self._rows("read").filter(key=self._key(key)).first()
        return json_copy(row.value) if row else default

    @transaction.atomic
    def set(self, key, value):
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
    def setdefault(self, key, default=None):
        Policy.objects.select_for_update().get(pk=self._policy_id)
        if key in self:
            return self.get(key)
        return self.set(key, default)

    @transaction.atomic
    def remove(self, key):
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
        return list(self._rows("read").values_list("key", flat=True))

    def __getitem__(self, key):
        return self.get(key)

    def __setitem__(self, key, value):
        self.set(key, value)

    def __contains__(self, key):
        return self._rows("read").filter(key=self._key(key)).exists()
