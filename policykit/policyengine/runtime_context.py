"""The script-facing capability objects. ORM state stays behind private attributes."""
import datetime
import math
from types import SimpleNamespace
from django.db import transaction
from django.utils import timezone
from policyengine.models import Policy, PolicyRun, ScheduledCallback, EventSubscription
from policyengine.state import StateStore, json_copy, readonly
from policyengine import events


class RunHandle:
    def __init__(self, context, run):
        self._ctx = context
        self._run = run

    @property
    def id(self):
        return str(self._run.pk)

    @property
    def status(self):
        self._run.refresh_from_db(fields=["status"])
        return self._run.status

    @property
    def state(self):
        return StateStore(
            self._ctx._policy, self._run, require=self._context()._require
        )

    def open_vote(
        self,
        target,
        title,
        options=None,
        ballot="one",
        scale=5,
        eligible_voters=None,
    ):
        """Open a vote belonging to this run."""
        return self._context().open_vote(
            target=target,
            title=title,
            options=options,
            ballot=ballot,
            scale=scale,
            eligible_voters=eligible_voters,
        )

    def get_vote(self, vote_id):
        """Access a vote belonging to this run."""
        return self._context().get_vote(vote_id)

    def _context(self):
        return PolicyRuntimeContext(
            self._ctx._policy,
            platform=self._ctx._platform,
            revision=self._run.revision,
            run=self._run,
            event=self._ctx._event,
            request=self._run.request,
            now=self._ctx._now,
        )

    def on(self, event_type, handler, where=None):
        """Listen only for this run; ctx.run will be bound when the handler executes."""
        return self._context().on(event_type, handler, where)

    def schedule(self, delay_seconds, handler):
        """Schedule a callback bound to this run and its pinned revision."""
        return self._context().schedule(delay_seconds, handler)

    @transaction.atomic
    def _transition(self, status):
        self._ctx._require("runs.manage")
        Policy.objects.select_for_update().get(pk=self._ctx._policy.pk)
        row = PolicyRun.objects.select_for_update().get(
            pk=self._run.pk, policy=self._ctx._policy
        )
        if row.status not in (PolicyRun.ACTIVE, PolicyRun.PAUSED, PolicyRun.ERROR):
            raise ValueError("This run has ended")
        row.status = status
        row.error = "" if status == PolicyRun.ACTIVE else row.error
        if status in (PolicyRun.COMPLETED, PolicyRun.CANCELLED):
            row.ended_at = self._ctx.now()
            row.subscriptions.update(active=False)
            row.callbacks.filter(fired_at__isnull=True).update(
                cancelled_at=self._ctx.now()
            )
            from policyengine.features.voting import close_run_votes

            close_run_votes(self._context(), row)
        row.save(update_fields=["status", "error", "ended_at", "updated_at"])
        self._run = row

    def complete(self):
        """End execution. Store approval, winners, or other outcomes in state first."""
        self._transition(PolicyRun.COMPLETED)

    def cancel(self):
        self._transition(PolicyRun.CANCELLED)

    def pause(self):
        self._transition(PolicyRun.PAUSED)

    def resume(self):
        """Resume listening; already failed deliveries are not replayed."""
        self._transition(PolicyRun.ACTIVE)


class RunAccess:
    def __init__(self, ctx):
        self._ctx = ctx

    def start(self, label="", state=None):
        """Explicitly create a workflow; ignored events need not create a run."""
        self._ctx._require("runs.manage")
        if self._ctx._installing:
            raise ValueError("setup registers listeners; runs start in handlers")
        if not isinstance(label, str) or len(label) > 200:
            raise ValueError("Run labels must be at most 200 characters")
        row = PolicyRun.objects.create(
            policy=self._ctx._policy,
            revision=self._ctx._revision,
            trigger_event=self._ctx._event,
            request=self._ctx._request,
            label=label,
        )
        handle = RunHandle(self._ctx, row)
        for key, value in (state or {}).items():
            handle.state.set(key, value)
        return handle

    def get(self, run_id):
        """Reopen an owned active/paused run by an explicitly stored ID. No history search."""
        self._ctx._require("runs.manage")
        try:
            row = PolicyRun.objects.get(
                pk=run_id,
                policy=self._ctx._policy,
                status__in=["active", "paused", "error"],
            )
        except (PolicyRun.DoesNotExist, ValueError):
            raise ValueError("No accessible active run with that ID") from None
        return RunHandle(self._ctx, row)


class RequestHandle:
    def __init__(self, ctx):
        self._ctx = ctx

    @property
    def id(self):
        return self._ctx._request.pk

    @property
    def status(self):
        self._ctx._request.refresh_from_db(fields=["status"])
        return self._ctx._request.status

    def approve(self):
        from policyengine.operations import decide_request

        return decide_request(self._ctx, True)

    def reject(self):
        from policyengine.operations import decide_request

        return decide_request(self._ctx, False)


class PolicyRuntimeContext:
    def __init__(
        self,
        policy,
        platform=None,
        revision=None,
        run=None,
        event=None,
        request=None,
        evaluation_context=None,
        now=None,
        installing=False,
    ):
        from policyengine.integration_registry import adapter_for

        self._policy = policy
        self._revision = revision or policy.active_revision
        self._run = run
        self._event = event
        self._request = request
        self._platform = (
            platform
            if platform is not None
            else adapter_for(policy.community, event.platform if event else None)
        )
        self._now = now
        self._installing = installing
        self._evaluation_context = evaluation_context
        self.registered_handlers = {}
        self.scheduled_rows = []

    def _validate_function(self, name):
        """The handler exists, and has the one signature every handler has.

        Checked here, at registration, so a wrong signature is an install
        error naming the function rather than a TypeError two days later when
        a timer fires.
        """
        from policyengine.script_runtime import (
            script_signatures,
            PolicyScriptError,
        )

        if not self._revision:
            return
        signatures = script_signatures(self._revision.script_code)
        if name not in signatures:
            raise PolicyScriptError(f"No top-level function '{name}' in this revision")
        if len(signatures[name]) != 2:
            raise PolicyScriptError(
                f"Handler '{name}' takes "
                f"{len(signatures[name])} argument(s); every handler takes two, "
                f"(event, ctx). A timer's event is the occurrence it was "
                f"scheduled from, or None."
            )

    def _require(self, capability):
        allowed = set(
            self._revision.capabilities if self._revision else self._policy.capabilities
        )
        # Current grants can revoke a capability even for an older pinned run.
        if capability not in allowed.intersection(self._policy.capabilities):
            raise PermissionError(f"Policy capability required: {capability}")
        if self._run:
            self._run.refresh_from_db(fields=["status"])
            if self._run.status in ("completed", "cancelled"):
                raise ValueError("This run has ended")

    @property
    def policy(self):
        return SimpleNamespace(
            id=self._policy.pk, name=self._policy.name, kind=self._policy.kind
        )

    @property
    def config(self):
        return readonly(
            self._revision.configuration
            if self._revision
            else self._policy.configuration
        )

    @property
    def store(self):
        return StateStore(self._policy, require=self._require)

    @property
    def run(self):
        return RunHandle(self, self._run) if self._run else None

    def start_run(self, label="", state=None):
        """Begin one governance process and return its handle.

        A flat verb, not ctx.runs.start: `ctx.run` (the run this delivery
        belongs to) and `ctx.runs` (the thing that makes runs) were two
        different kinds of object one letter apart, which is a trap. Now
        there is exactly one noun called run -- ctx.run -- and starting one
        is a verb like every other thing a policy does.
        """
        return RunAccess(self).start(label=label, state=state)

    def get_run(self, run_id):
        """Reopen an owned active/paused run by an ID the policy stored itself."""
        return RunAccess(self).get(run_id)

    @property
    def request(self):
        return (
            RequestHandle(self)
            if self._request and self._request.authority_id == self._policy.pk
            else None
        )

    def open_vote(
        self,
        target,
        title,
        options=None,
        ballot="one",
        scale=5,
        eligible_voters=None,
    ):
        """Open a vote. ballot="one" is a single choice, "score" a 1..scale rating.

        A flat verb, like post_message and create_channel, because this DOES
        something. The old ctx.votes read like a collection of every vote the
        policy ever held, and it never was one.
        """
        from policyengine.features.voting import Voting

        return Voting(self).open(
            target=target,
            title=title,
            options=options,
            ballot=ballot,
            scale=scale,
            eligible_voters=eligible_voters,
        )

    def get_vote(self, vote_id):
        """Access a vote owned by this policy, and by this run when one is bound."""
        from policyengine.features.voting import Voting

        return Voting(self).get(vote_id)

    def now(self):
        return self._now() if callable(self._now) else self._now or timezone.now()

    def get_channels(self):
        self._require("platform.read")
        return self._platform.get_channels()

    def get_channel(self, channel_id):
        return next((c for c in self.get_channels() if c.id == channel_id), None)

    def get_user(self, user_id):
        self._require("platform.read")
        return self._platform.get_user(user_id)

    def get_members(self):
        self._require("platform.read")
        from policyengine.models import CommunityUser

        return [
            SimpleNamespace(
                id=u.username,
                name=u.readable_name,
                roles=[r.role_name for r in u.get_roles()],
            )
            for u in CommunityUser.objects.filter(
                community__community=self._policy.community
            )
        ]

    def get_message_reactions(self, channel_id, timestamp):
        self._require("platform.read")
        return json_copy(self._platform.get_message_reactions(channel_id, timestamp))

    def _effect(self, capability):
        self._require(capability)
        if self._installing:
            raise ValueError(
                "setup may register listeners and initialize state, but cannot perform external actions"
            )

    def post_message(self, target_id, text, blocks=None):
        """Post to a channel or a person. `text` is required; `blocks` are optional.

        `text` is the notification and the fallback, so it must stand alone --
        structured blocks are an improvement for people reading the channel,
        not a replacement for the line that reaches a phone.
        """
        self._effect("platform.post_message")
        from policyengine import messages

        return self._platform.post_message(
            target_id, text, blocks=messages.validate(blocks)
        )

    def create_channel(self, name, members=(), private=True):
        """Open a channel for this process and return {"id", "name"}.

        Private by default: a policy that opens a channel is almost always
        doing it to keep a case off the main channel, so the safe default is
        the quiet one. `members` are invited after creation, and a member the
        platform refuses is reported rather than silently dropped.
        """
        self._effect("platform.create_channel")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("A channel needs a name")
        people = [members] if isinstance(members, str) else list(members or [])
        return json_copy(
            self._platform.create_channel(
                name.strip(), members=people, private=bool(private)
            )
        )

    def execute_action(self, action_type, **params):
        """Execute an explicitly granted operation. Does not decide the incoming event."""
        self._effect(f"action:{action_type}")
        from policyengine.script_runtime import _build_action

        return self._platform.execute_action(
            _build_action(self._platform, action_type, params)
        )

    def on(self, event_type, handler, where=None):
        """Register a conservative subscription. Complex validation stays in the handler."""
        self._require("events.listen")
        from policyengine.script_runtime import _require_top_level_function

        name = _require_top_level_function(handler, "ctx.on")
        self._validate_function(name)
        subscription = events.register(
            self._policy, self._revision, self._run, event_type, name, where
        )
        self.registered_handlers.setdefault(event_type, [])
        if name not in self.registered_handlers[event_type]:
            self.registered_handlers[event_type].append(name)
        return subscription

    def off(self, subscription_id):
        self._require("events.listen")
        EventSubscription.objects.filter(
            pk=subscription_id, policy=self._policy, run=self._run
        ).update(active=False)

    def schedule(self, delay_seconds, handler):
        """One durable callback, called with (event, ctx) like every handler.

        There are deliberately no saved arguments. They used to exist, and
        they gave callbacks a different signature from event handlers for the
        sake of data that belongs in run state anyway -- state survives
        restarts, is readable afterwards, and is already where the rest of the
        process keeps what it knows.
        """
        self._require("schedule")
        from policyengine.script_runtime import _require_top_level_function

        name = _require_top_level_function(handler, "ctx.schedule")
        self._validate_function(name)
        delay = float(delay_seconds)
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("Delay must be a finite, nonnegative number of seconds")
        row = ScheduledCallback.objects.create(
            policy=self._policy,
            revision=self._revision,
            run=self._run,
            request=self._request,
            # The occurrence that led here, so the callback's `event` argument
            # means something instead of being None by construction.
            event=self._event,
            run_at=self.now() + datetime.timedelta(seconds=delay),
            function_name=name,
            args=[],
        )
        self.scheduled_rows.append(row)
        return str(row.pk)

    def cancel_timer(self, timer_id):
        self._require("schedule")
        ScheduledCallback.objects.filter(
            pk=timer_id, policy=self._policy, run=self._run, fired_at__isnull=True
        ).update(cancelled_at=self.now())

    def log(self, message, level="info"):
        from django_db_logger.models import EvaluationLog
        import logging

        EvaluationLog.objects.create(
            community=self._policy.community,
            run=self._run,
            event=self._event,
            policy_str=str(self._policy),
            action_str=self._event.event_type if self._event else "scheduled callback",
            logger_name="policy.runtime",
            level=getattr(logging, level.upper(), logging.INFO),
            msg=str(message),
        )

    def approve(self):
        """Compatibility spelling for ctx.request.approve(); only valid for a governed request."""
        if not self.request:
            raise ValueError(
                "This event is an observation, not a request this policy may approve"
            )
        return self.request.approve()

    def reject(self):
        """Reject an explicit request. Never deletes an observed platform message."""
        if not self.request:
            raise ValueError(
                "This event is an observation, not a request this policy may reject"
            )
        return self.request.reject()
