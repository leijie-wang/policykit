"""Restricted script execution, immutable installation and runtime manifest.

Durable subscriptions and run lifecycle live in events.py/runtime_context.py.
Integrations register their adapters; this module contains no platform implementation.
"""
import datetime
import ast
from functools import lru_cache
import inspect
import json
import logging
import types
from pathlib import Path

from django.utils import timezone

from RestrictedPython import compile_restricted, RestrictingNodeTransformer
from RestrictedPython.Eval import default_guarded_getitem, default_guarded_getiter
from RestrictedPython.Guards import (
    safer_getattr,
    guarded_unpack_sequence,
    guarded_iter_unpack_sequence,
)

from policyengine.script_guards import (
    policykit_builtins,
    _guarded_import,
    _hook_writable,
    guarded_getattr,
    guarded_inplace,
)

logger = logging.getLogger(__name__)


class ScriptRestrictingNodeTransformer(RestrictingNodeTransformer):
    """Allow only pre-injected modules while preserving RestrictedPython name checks."""

    def visit_Import(self, node):
        if any(alias.name not in policykit_builtins for alias in node.names):
            self.error(node, "This module is not available to policy scripts.")
        return super().visit_Import(node)

    def visit_ImportFrom(self, node):
        if node.level or node.module not in policykit_builtins:
            self.error(node, "This module is not available to policy scripts.")
        return super().visit_ImportFrom(node)


class PolicyScriptError(Exception):
    """A policy script violated the runtime contract (bad ctx.schedule target,
    unserialisable argument, missing entry point...). Raised with a message
    aimed at whoever has to fix the script."""


# --------------------------------------------------------------------------
# Sandboxed execution
# --------------------------------------------------------------------------


@lru_cache(maxsize=128)
def _compiled_script(script_code):
    return compile_restricted(
        script_code,
        filename="<policy_script>",
        mode="exec",
        policy=ScriptRestrictingNodeTransformer,
    )


@lru_cache(maxsize=128)
def script_functions(script_code):
    return frozenset(
        n.name for n in ast.parse(script_code).body if isinstance(n, ast.FunctionDef)
    )


@lru_cache(maxsize=128)
def script_signatures(script_code):
    """{name: [parameter names]} for the script's top-level functions.

    Used to reject a handler with the wrong arity at install time rather than
    at fire time. Every handler in this runtime takes (event, ctx) -- there is
    one shape, so there is one thing to check.
    """
    return {
        node.name: [arg.arg for arg in node.args.args]
        for node in ast.parse(script_code).body
        if isinstance(node, ast.FunctionDef)
    }


def execute_policy_script(script_code, func_name, *args, **kwargs):
    """Compile one complete script with shared globals and call its entry point."""
    namespace = build_script_namespace()
    byte_code = _compiled_script(script_code)
    exec(byte_code, namespace)

    func = namespace.get(func_name)
    if not callable(func):
        # List only what the SCRIPT defined, not the names the sandbox injects.
        injected = set(build_script_namespace())
        defined = sorted(
            n
            for n, v in namespace.items()
            if callable(v) and not n.startswith("_") and n not in injected
        )
        raise PolicyScriptError(
            f"policy script has no top-level function '{func_name}' "
            f"(defines: {', '.join(defined) or 'nothing'})"
        )
    return func(*args, **kwargs)


def run_script(policy, ctx, phase, handler, *, revision, run=None, event=None, detail=None):
    """Enter a policy's own code once, and record what happened. One doorway.

    Three things wake a policy: an install, an event, a timer. The last two
    differ only in what woke them -- the nested transaction, the clock, the
    diagnostic on both branches, marking a failed run, telling the community
    log -- and that was written out twice, once in engine._deliver_to and
    once in run_scheduled_callback, with the usual result that a fix to one
    was a fix to one.

    The script's writes go in a nested transaction that rolls back on
    failure, while whatever the caller committed first survives it: an
    EventDelivery claim, a fired_at stamp. "This ran and raised" must never
    look like "this has not run yet". The diagnostic is written after that
    rollback, so the reason for a failure outlives the failure.

    Returns None on success, or the error text. Raising is left to the caller
    because a failure means different things: an event delivery records it on
    the delivery row and carries on, a timer propagates it to the poller.
    """
    from policyengine.models import PolicyDiagnostic, PolicyRun
    from policyengine import diagnostics
    from policyengine.events import public_event
    from django.db import transaction

    common = dict(
        handler=handler,
        revision=revision,
        run=run,
        event=event,
        detail=detail or {},
    )
    clock = diagnostics.timed()
    try:
        with transaction.atomic(), clock:
            # (event, ctx) whatever woke this: the occurrence, or None for a
            # timer that has none. One handler signature in the whole system.
            execute_policy_script(
                revision.script_code,
                handler,
                public_event(event) if event is not None else None,
                ctx,
            )
    except Exception as exc:
        error = diagnostics.describe(exc)
        diagnostics.record(
            policy,
            phase,
            status=PolicyDiagnostic.ERROR,
            exc=exc,
            script_code=revision.script_code,
            duration_ms=clock.ms,
            **common,
        )
        if run is not None:
            PolicyRun.objects.filter(pk=run.pk).update(status="error", error=error)
        ctx.log(f"{handler} failed: {error}", "error")
        return error
    diagnostics.record(
        policy, phase, status=PolicyDiagnostic.OK, duration_ms=clock.ms, **common
    )
    return None


def build_script_namespace():
    """The restricted globals a policy script runs in."""

    def _apply(f, *a, **kw):
        return f(*a, **kw)

    return {
        "__builtins__": {
            **policykit_builtins,
            "__import__": _guarded_import,
        },
        "_getitem_": default_guarded_getitem,
        "_getiter_": default_guarded_getiter,
        "_unpack_sequence_": guarded_unpack_sequence,
        "_iter_unpack_sequence_": guarded_iter_unpack_sequence,
        "_getattr_": guarded_getattr,
        "_inplacevar_": guarded_inplace,
        "_write_": _hook_writable,
        "_apply_": _apply,
        "hasattr": lambda obj, attr: hasattr(obj, attr),
    }


def _require_top_level_function(func, where):
    """
    Return the name to persist for `func`, or raise PolicyScriptError.

    Closures are rejected rather than introspected: the whole point is that
    only a NAME survives to fire time, so anything whose behaviour depends on
    captured state cannot be reconstructed. Failing loudly here beats firing a
    subtly wrong callback two days later.
    """
    if isinstance(func, str):
        return func

    if inspect.ismethod(func):
        raise PolicyScriptError(
            f"{where} needs a plain top-level function, but got the bound method "
            f"'{getattr(func, '__qualname__', func)}'. Define a module-level function "
            f"in the policy script and pass any state as plain arguments instead."
        )
    if not inspect.isfunction(func):
        raise PolicyScriptError(
            f"{where} needs a plain top-level function, but got {type(func).__name__} "
            f"({func!r}). Define it with `def` at the top level of the policy script."
        )

    name = func.__name__
    if name == "<lambda>":
        raise PolicyScriptError(
            f"{where} needs a named top-level function, but got a lambda. Only a function "
            f"NAME can be stored and resolved again later, and a lambda has none. Define it "
            f"with `def` at the top level of the policy script."
        )
    if func.__closure__:
        captured = ", ".join(func.__code__.co_freevars) or "outer variables"
        raise PolicyScriptError(
            f"{where} got '{name}', which is a closure (it captures {captured}). Only a "
            f"function NAME is stored, so captured values would be lost by the time it runs. "
            f"Define '{name}' at the top level, and put what it needs in run state: "
            f"ctx.run.state.set(key=..., value=...) before, ctx.run.state.get(key=...) "
            f"inside. State survives a restart; a captured variable does not."
        )
    qualname = getattr(func, "__qualname__", name)
    if qualname != name:
        raise PolicyScriptError(
            f"{where} got '{qualname}', which is defined inside another function. Only a "
            f"top-level function can be resolved again by name later -- move '{name}' to the "
            f"top level of the policy script."
        )
    return name


# --------------------------------------------------------------------------
# Platform adapter: everything that touches the outside world
# --------------------------------------------------------------------------


class PlatformAdapter:
    """
    The only part of the runtime that talks to a real platform. Kept separate
    from store/on/schedule so a sandbox or test can swap in a fake adapter and
    reuse PolicyRuntimeContext as-is, with no duplicated persistence logic.
    """

    platform = None

    @classmethod
    def action_events(cls):
        return {}

    @classmethod
    def event_specs(cls):
        return []

    def get_channels(self):
        raise NotImplementedError

    def get_user(self, user_id):
        raise NotImplementedError

    def get_message_reactions(self, channel_id, timestamp):
        raise NotImplementedError

    def post_message(self, target_id, text, blocks=None, thread_id=None):
        """`blocks` arrive already validated by policyengine.messages."""
        raise NotImplementedError

    def create_channel(self, name, members=(), private=False):
        """A private space for one governance process, returning its id.

        Deliberation that belongs to one report, one appeal or one case does
        not belong in the channel everybody reads. A policy that can only post
        messages has to choose between leaking the case and holding it in
        threads nobody can be added to.
        """
        raise NotImplementedError

    def count_members(self):
        raise NotImplementedError

    def voting_provider(self):
        raise PolicyScriptError("This integration does not offer voting")

    @classmethod
    def action_classes(cls):
        """{codename: GovernableAction subclass} that ctx.execute_action() can
        run on this platform. None by default."""
        return {}

    def execute_action(self, action):
        """Run an unsaved, already-validated GovernableAction on the platform."""
        raise NotImplementedError


def _build_action(adapter, action_type, params):
    """
    Turn a ctx.execute_action() call into an unsaved instance of the
    platform's own GovernableAction model.
    """
    from django.core.exceptions import ValidationError

    if not isinstance(action_type, str):
        raise PolicyScriptError(
            "ctx.execute_action() takes an action type name first, e.g. "
            "ctx.execute_action('slackpinmessage', channel=..., timestamp=...)."
        )
    available = adapter.action_classes()
    action_cls = available.get(action_type)
    if action_cls is None:
        raise PolicyScriptError(
            f"Unknown action type '{action_type}'. This deployment supports: "
            f"{', '.join(sorted(available)) or 'none'}."
        )

    allowed = list(action_cls.EXECUTE_PARAMETERS)
    unexpected = sorted(set(params) - set(allowed))
    if unexpected:
        raise PolicyScriptError(
            f"ctx.execute_action('{action_type}') got unexpected parameter(s): {', '.join(unexpected)}. "
            f"It takes: {', '.join(allowed)}."
        )

    action = action_cls(**params)
    try:
        action.full_clean(
            exclude=[f.name for f in action_cls._meta.fields if f.name not in allowed],
            validate_unique=False,
        )
    except ValidationError as e:
        problems = "; ".join(
            f"{name}: {' '.join(msgs)}" for name, msgs in e.message_dict.items()
        )
        raise PolicyScriptError(
            f"ctx.execute_action('{action_type}') got invalid parameters -- {problems}"
        )
    return action


def _namespace(raw=None, **fields):
    """Public adapter data; raw platform and ORM objects are deliberately omitted."""
    return types.SimpleNamespace(**fields)


from policyengine.integration_registry import adapter_class
from policyengine.state import StateStore as PolicyStore
from policyengine.runtime_context import PolicyRuntimeContext


def __getattr__(name):
    if name == "SlackPlatformAdapter":
        return adapter_class()
    raise AttributeError(name)


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------

# Which attribute of a legacy action becomes which event.data key, for
# whichever of them that action has.
_EVENT_DATA_ATTRS = (("text", "text"), ("channel", "channel_id"))

# The whole event object a handler receives. Everything a platform sent lives
# under event.data; everything here is the engine's own, and is the same set a
# `where` filter can name without the data. prefix.
EVENT_ATTRIBUTES = (
    "id",
    "type",
    "data",
    "actor_id",
    # "member", "bot" or "system" -- see events.author_of
    "author",
    "timestamp",
    "mode",
    "platform_id",
)


def action_to_event(action):
    """
    Wrap a real PolicyKit action as the event object scripts expect. Attribute
    access (event.data, event.actor_id), not a dict -- that is what real
    generated scripts use.
    """
    from policyengine.models import ExecutedActionTriggerAction, WebhookTriggerAction

    if isinstance(action, ExecutedActionTriggerAction):
        action = action.action
    action_type = getattr(action, "action_type", type(action).__name__.lower())
    timestamp = getattr(action, "timestamp", None)
    webhook = isinstance(action, WebhookTriggerAction)
    data = (
        {**(action.data or {}), "action_type": action_type}
        if webhook and isinstance(action.data, dict)
        else {"action_type": action_type}
    )
    if hasattr(action, "script_event_data"):
        data.update(action.script_event_data())
    for attr, key in _EVENT_DATA_ATTRS:
        if hasattr(action, attr):
            data[key] = getattr(action, attr)
    if timestamp:
        # Scripts use these interchangeably to point at "the message this was";
        # for Slack both are the message ts.
        data["timestamp"] = timestamp
        data["message_id"] = timestamp

    initiator = getattr(action, "initiator", None)
    return types.SimpleNamespace(
        type=action.event_type
        if webhook
        else adapter_class()
        .action_events()
        .get(action_type, f"{action._meta.app_label}.{action_type}"),
        data=data,
        actor_id=getattr(initiator, "username", None),
        timestamp=timestamp,
    )


def event_type_to_action_type_codename(event_type):
    """Reverse of ACTION_TYPE_TO_EVENT_TYPE, for deriving which ActionTypes a
    script's registered events correspond to. None for an unknown event type --
    the caller reports it rather than this guessing."""
    return {v: k for k, v in adapter_class().action_events().items()}.get(event_type)


# --------------------------------------------------------------------------
# Manifest: what a script can use on this deployment
# --------------------------------------------------------------------------


def _describe_methods(cls, prefix):
    """Signature and summary for each public method, for the runtime manifest.

    The summary is the docstring's FIRST paragraph only. The paragraphs after
    it explain why the engine is shaped this way, which is written for whoever
    maintains it; repeating it in the manifest turns an API reference into a
    design diary and spends the reader's attention on names that no longer
    exist.
    """
    methods = []
    for name, fn in inspect.getmembers(cls, inspect.isfunction):
        if name.startswith("_"):
            continue
        params = list(inspect.signature(fn).parameters.values())[1:]
        doc = (inspect.getdoc(fn) or "").split("\n\n")[0]
        methods.append(
            {
                "name": f"{prefix}{name}",
                "signature": f"{prefix}{name}({', '.join(str(p) for p in params)})",
                "description": " ".join(doc.split()),
            }
        )
    return methods


def _describe_actions(adapter_cls):
    actions = []
    for codename, cls in sorted(adapter_cls.action_classes().items()):
        variables = {
            v["name"]: v for v in getattr(cls, "EXECUTE_VARIABLES", None) or []
        }
        params = []
        for name in cls.EXECUTE_PARAMETERS:
            field = cls._meta.get_field(name)
            variable = variables.get(name, {})
            params.append(
                {
                    "name": name,
                    "label": variable.get("label") or str(field.verbose_name),
                    "required": not field.blank,
                    "type": variable.get("type") or field.get_internal_type(),
                    "entity": variable.get("entity"),
                }
            )
        actions.append(
            {
                "type": codename,
                "description": (
                    getattr(cls, "ACTION_NAME", None) or str(cls._meta.verbose_name)
                ).strip(),
                "params": params,
            }
        )
    return actions


MANIFEST_PATH = Path(__file__).with_name("generated_policy_manifest.json")


def build_manifest(adapter_cls=None):
    """
    Everything a generated script can rely on, derived from this runtime's own
    code rather than written by hand.
    """
    from django.apps import apps

    adapter_cls = adapter_cls or adapter_class()
    models_by_codename = {model._meta.model_name: model for model in apps.get_models()}

    events = []
    for codename, event_type in adapter_cls.action_events().items():
        model = models_by_codename.get(codename)
        fields = ["action_type"] + [
            key for attr, key in _EVENT_DATA_ATTRS if hasattr(model, attr)
        ]
        if hasattr(model, "timestamp"):
            fields += ["timestamp", "message_id"]
        events.append({"type": event_type, "data_fields": fields})

    from policyengine.runtime_context import RunHandle
    from policyengine.features.voting import VoteHandle

    return {
        "runtime": "policykit-script-v2",
        "state_scopes": {
            "ctx.store": "Policy-owned shared state",
            "ctx.run.state": "Run-owned state",
            "ctx.config": "Read-only configuration pinned to the revision",
        },
        "run_methods": _describe_methods(RunHandle, "run."),
        "vote_methods": _describe_methods(VoteHandle, "vote."),
        "run_properties": ["id", "status", "state"],
        "request_properties": ["id", "status"],
        "conventions": (
            "One shape for everything. Every handler takes exactly (event, ctx), "
            "including timer callbacks, whose event is the occurrence they were "
            "scheduled from or None. A function handed to the engine is always the "
            "`handler` argument. Listener calls are (event_type, handler, where) in "
            "that order: ctx.on, run.on, vote.on. Things the policy DOES are flat "
            "verbs on ctx -- post_message, create_channel, open_vote, get_vote, "
            "start_run, get_run, schedule, approve, reject, on. Things it reads or "
            "holds are namespaces -- ctx.store, ctx.config, ctx.run, ctx.request. "
            "There is exactly one noun called run, ctx.run, and it is the run this "
            "delivery belongs to. A key/value call takes `key` first. Call "
            "everything with keyword arguments: argument order is not a promise, "
            "names are."
        ),
        "vote_properties": ["id", "status"],
        "routing": (
            "Every `where` field is a path on the event object the handler "
            "receives: event.data['channel_id'] is 'data.channel_id', event.author "
            "is 'author'. data.* is the platform's own payload for this event type "
            "(see events below); the rest is the engine's. The prefix is what tells "
            "a reader which is which. "
            "where filters on author/actor_id/mode/platform_id/data.<field>, one "
            "operator per field: a scalar for equality, {'one_of': [...]}, "
            "{'is_not': value or [values]}, {'starts_with': text}, "
            "{'starts_with_any_case': text}, {'contains': text}, "
            "{'contains_any_case': text}, {'exists': bool}. Every operator is "
            "named as the predicate it is; matching is case-sensitive unless the "
            "name says any_case, because an id that differs in case is a "
            "different id. Use "
            "{'author': 'member'} to hear only identified community members -- "
            "that is how a policy avoids answering its own messages, and it "
            "replaces the older bot_id/actor_id pair. 'bot' is any app including "
            "this policy's own output; 'system' is an occurrence with no actor. "
            "No regex or numeric comparison: anything else stays in the handler. "
            "Run listeners bind ctx.run."
        ),
        "platform": adapter_cls.platform,
        "diagnostics": (
            "The engine records every attempt to run this script -- install, "
            "event handler and timer -- with the traceback through the script's "
            "own lines, and records any subscription that was one filter "
            "condition away from firing. Read them with GET agent/diagnostics "
            "or `manage.py policy_diagnostics --failures`. A rehearsal report "
            "carries the same records as scenario.diagnostics and "
            "scenario.near_misses. Do not add logging to make a failure "
            "visible; ctx.log() is for what only the policy knows."
        ),
        "ctx_methods": _describe_methods(PolicyRuntimeContext, "ctx.")
        + _describe_methods(PolicyStore, "ctx.store."),
        "event_attributes": list(EVENT_ATTRIBUTES),
        "events": events
        + adapter_cls.event_specs()
        + [
            # The voting feature builds this payload itself; nothing else puts
            # a vote_id on an event. See features/voting.emit_vote_event.
            {"type": "vote.changed", "data_fields": ["vote_id", "run_id", "scope"]},
            {"type": "vote.closed", "data_fields": ["vote_id", "run_id", "scope"]},
        ],
        "actions": _describe_actions(adapter_cls),
    }


def manifest_json():
    return json.dumps(build_manifest(), indent=2) + "\n"


def build_deployment_context(community, platform=None):
    """
    The live facts about one community that a script generator needs.
    """
    platform = platform or adapter_class()(community)
    return {
        "platform": platform.platform,
        "community_name": community.community_name,
        "channels": [{"id": c.id, "name": c.name} for c in platform.get_channels()],
        "roles": [role.role_name for role in community.get_roles()],
        "member_count": platform.count_members(),
    }


# --------------------------------------------------------------------------
# Install and dispatch
# --------------------------------------------------------------------------


def registered_handlers(policy):
    """{event_type: [handler, ...]} for a policy's own listeners. Derived, never stored.

    The subscription rows are the truth about what a policy listens to, and
    they carry what this shape cannot: the filters, whether a listener belongs
    to one run, and which revision registered it. A copy cached on Policy
    could only ever be a staler, poorer answer to the same question -- it
    could not even tell you that ctx.off() had since retired a listener.

    Run-scoped listeners are excluded on purpose: this answers "what does this
    policy listen to when nothing is in flight", which is what an author
    reading the UI wants to know.
    """
    handlers = {}
    for event_type, handler in (
        policy.subscriptions.filter(active=True, run__isnull=True)
        .order_by("created_at", "pk")
        .values_list("event_type", "handler")
    ):
        handlers.setdefault(event_type, []).append(handler)
    return handlers


def install_script_policy(policy, platform=None, force=False):
    """Install, and record the attempt whether or not it worked.

    Installation is one transaction, so a setup() that raises leaves no
    revision and no listeners behind -- and, without this wrapper, no record
    either. A policy that cannot even be installed is the first thing the
    coding agent needs to read about, so the diagnostic is written after the
    rollback rather than inside it.
    """
    from policyengine.models import PolicyDiagnostic
    from policyengine import diagnostics

    clock = diagnostics.timed()
    try:
        with clock:
            handlers = _install_script_policy(policy, platform=platform, force=force)
    except Exception as exc:
        diagnostics.record(
            policy,
            PolicyDiagnostic.INSTALL,
            status=PolicyDiagnostic.ERROR,
            handler="setup",
            exc=exc,
            script_code=policy.script_code,
            duration_ms=clock.ms,
            detail={"force": force, "revision_attempted": policy.revisions.count() + 1},
        )
        raise
    diagnostics.record(
        policy,
        PolicyDiagnostic.INSTALL,
        status=PolicyDiagnostic.OK,
        handler="setup",
        revision=policy.active_revision,
        duration_ms=clock.ms,
        detail={"force": force, "handlers": handlers or {}},
    )
    return handlers


def _install_script_policy(policy, platform=None, force=False):
    """Publish a revision, cancel everything in flight, and rebuild the listeners.

    Reinstalling ends every active run of this policy. The alternative -- letting
    live runs finish on the code they started with -- is defensible, but it means
    one reinstall leaves two versions of the policy running at once, and the
    reader of a channel cannot tell which one answered them. Ending them is
    blunt and legible: after an install, the only behaviour is the new one.
    """
    from django.db import transaction
    from policyengine.models import Policy, PolicyRevision
    from policyengine.runtime_models import PolicyRun, default_capabilities
    from policyengine.features.voting import close_run_votes
    from policyengine import events
    import ast

    with transaction.atomic():
        Policy.objects.select_for_update().get(pk=policy.pk)
        if policy.initialized and policy.active_revision_id and not force:
            return registered_handlers(policy)
        if policy.kind not in dict(Policy.POLICY_KIND):
            raise PolicyScriptError(
                "Policies have platform or constitution scope; use subscriptions for triggers"
            )
        if not isinstance(policy.configuration, dict):
            raise PolicyScriptError("Policy configuration must be a JSON object")
        allowed = set(default_capabilities()) | {"governance.decide"}
        cls = platform if platform else adapter_class()
        allowed.update(f"action:{name}" for name in cls.action_classes())
        if (
            not isinstance(policy.capabilities, list)
            or set(policy.capabilities) - allowed
        ):
            raise PolicyScriptError("Unsupported policy capabilities")
        compile_restricted(
            policy.script_code,
            filename="<policy_script>",
            mode="exec",
            policy=ScriptRestrictingNodeTransformer,
        )
        revision = PolicyRevision.objects.create(
            policy=policy,
            number=policy.revisions.count() + 1,
            script_code=policy.script_code,
            configuration=policy.configuration,
            capabilities=policy.capabilities,
        )
        # Stop every run of the previous revision, then retire ALL of this
        # policy's listeners and timers -- run-scoped ones included. Leaving
        # run-scoped subscriptions alive was the old behaviour and it made the
        # outcome depend on where the author had put ctx.on: a run driven from
        # setup() died, a run driven from run.on() carried on.
        now = timezone.now()
        in_flight = list(
            policy.runs.filter(status__in=[PolicyRun.ACTIVE, PolicyRun.PAUSED])
        )
        for run in in_flight:
            # Close each run's open votes through the feature, not in bulk: a
            # cancelled run must not leave live buttons in the channel that
            # nothing is listening to. This also greys out the Slack message.
            close_run_votes(
                PolicyRuntimeContext(
                    policy, platform=platform, revision=run.revision, run=run
                ),
                run,
            )
        policy.runs.filter(pk__in=[run.pk for run in in_flight]).update(
            status=PolicyRun.CANCELLED, ended_at=now
        )
        events.retire(policy.subscriptions.all())
        policy.scheduled_callbacks.filter(
            fired_at__isnull=True, cancelled_at__isnull=True
        ).update(cancelled_at=now)
        ctx = PolicyRuntimeContext(
            policy, platform=platform, revision=revision, installing=True
        )
        execute_policy_script(revision.script_code, "setup", ctx)
        names = {
            n.name
            for n in ast.parse(revision.script_code).body
            if isinstance(n, ast.FunctionDef)
        }
        referenced = set(
            revision.eventsubscription_set.values_list("handler", flat=True)
        )
        if referenced - names:
            raise PolicyScriptError(
                "A subscription references a missing top-level function"
            )
        policy.active_revision = revision
        policy.initialized = True
        policy.save(update_fields=["active_revision", "initialized"])
        return ctx.registered_handlers


def dispatch_event(policy, event, platform=None):
    from policyengine.engine import record_event, deliver_event
    from policyengine.models import PolicyEvent

    if not isinstance(event, PolicyEvent):
        event = record_event(
            policy.community,
            event.type,
            event.data,
            actor_id=getattr(event, "actor_id", ""),
            mode=getattr(event, "mode", "observed"),
        )
    return deliver_event(event, adapter=platform, policy=policy, raise_errors=True)


def run_scheduled_callback(row, platform=None):
    """Fire one due timer. The poller has already claimed the row."""
    from policyengine.models import PolicyDiagnostic
    from policyengine.engine import PolicyEngineError

    if not row.revision_id:
        raise PolicyScriptError(
            "Legacy callbacks are archived; they cannot execute on the run runtime"
        )
    # A timer scheduled from an occurrence is handed that occurrence; one
    # scheduled from a run with no event of its own gets the run's trigger.
    occurrence = row.event or (row.run.trigger_event if row.run_id else None)
    ctx = PolicyRuntimeContext(
        row.policy,
        platform=platform,
        revision=row.revision,
        run=row.run,
        event=occurrence,
        request=row.request,
    )
    error = run_script(
        row.policy,
        ctx,
        PolicyDiagnostic.CALLBACK,
        row.function_name,
        revision=row.revision,
        run=row.run,
        event=occurrence,
        detail={"scheduled_for": row.run_at.isoformat()},
    )
    if error:
        # Propagated so the poller logs which timer failed. It does not retry:
        # the row is already stamped fired, so one bad callback cannot wedge
        # the queue behind it.
        raise PolicyEngineError(error)
