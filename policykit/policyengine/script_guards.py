from RestrictedPython import safe_builtins, utility_builtins
from RestrictedPython.Guards import safer_getattr
import operator

# permitted modules
import datetime
import base64
import itertools
import json
import re
import collections

policykit_builtins = {
    # see: https://restrictedpython.readthedocs.io/en/latest/usage/policy.html#predefined-builtins
    **safe_builtins,
    "any": any,
    "all": all,
    "sum": sum,
    "min": min,
    "max": max,
    "list": list,
    "dict": dict,
    "enumerate": enumerate,
    "sorted": sorted,
    "reversed": reversed,
    "zip": zip,
    "iter": iter,
    "next": next,
    # standard modules like math, random, string and set.
    **utility_builtins,
    # other modules that are permitted in policies, like datetime and json
    "datetime": datetime,
    "base64": base64,
    "itertools": itertools,
    "json": json,
    "re": re,
    "collections": collections,
}


def _hook_writable(obj):
    """Allow writes to script containers and the persistent policy store."""
    from policyengine.script_runtime import PolicyStore

    if isinstance(obj, PolicyStore):
        return obj
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, list):
        return obj
    raise SyntaxError(
        "Restricted, Cannot write outside restricted defined class/objects"
    )


def _guarded_import(mname, globals=None, locals=None, fromlist=None, level=None):
    """
    Special case to allow builting import for time module. For some reason this is invoked from datetime.strftime()
    Fixes https://github.com/amyxzhang/policykit/issues/534

    Also satisfies an `import X` for a module that is ALREADY provided to
    policy code as a pre-injected name (datetime, json, random, ...). That
    grants no new capability -- the same module object is already reachable
    without importing -- it just stops a redundant import statement from being
    fatal. Generated policy scripts emit these despite being told not to, and
    the failure was otherwise a hard SyntaxError on an otherwise fine script.
    Anything not already provided is still refused.
    """
    if mname in policykit_builtins:
        return policykit_builtins[mname]
    if mname == "time":
        return __import__(mname, globals or {}, locals or {}, fromlist or ())
    raise SyntaxError(f"Restricted, cannot import '{mname}'")


_MISSING = object()


def guarded_getattr(obj, name):
    from django.db.models import Model, QuerySet, Manager
    if isinstance(obj, (Model, QuerySet, Manager)):
        raise AttributeError("Database objects are not part of the script API")
    value = safer_getattr(obj, name, default=_MISSING)
    if value is _MISSING:
        raise AttributeError(f"{type(obj).__name__} has no attribute {name!r}")
    return value


def guarded_inplace(op, left, right):
    operations = {
        "+=": operator.iadd,
        "-=": operator.isub,
        "*=": operator.imul,
        "/=": operator.itruediv,
        "//=": operator.ifloordiv,
        "%=": operator.imod,
        "**=": operator.ipow,
        "<<=": operator.ilshift,
        ">>=": operator.irshift,
        "&=": operator.iand,
        "|=": operator.ior,
        "^=": operator.ixor,
        "@=": operator.imatmul,
    }
    return operations[op](left, right)
