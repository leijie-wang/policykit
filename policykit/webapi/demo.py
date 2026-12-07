"""Local test fixtures and an explicit adapter that makes no platform requests."""
import logging
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from policyengine import script_runtime
from policyengine.models import Policy
from policyengine.state import StateStore
from webapi.models import DemoEvent

TEAM_ID = "POLICYKIT_LOCAL_DEMO"
USERNAME = "policykit-demo-admin"

SAMPLE_POLICIES = [
    {
        "name": "Message review",
        "description": "Classify a message and finish a review run. Local events only.",
        "script_code": '''def setup(ctx):
    ctx.on("message_posted", review_message)

def review_message(event, ctx):
    text = event.data.get("text", "")
    run = ctx.start_run("Message review")
    run.state.set("message", text)
    if "spam" in text.lower():
        ctx.log("Message rejected by the spam rule")
        run.state.set("outcome", "rejected")
    else:
        run.state.set("outcome", "approved")
    run.complete()
''',
    },
    {
        "name": "Report acknowledgements",
        "description": "Acknowledge messages beginning with report: and count received reports.",
        "script_code": '''def setup(ctx):
    ctx.on("message_posted", acknowledge_report)

def acknowledge_report(event, ctx):
    if event.data.get("text", "").lower().startswith("report:"):
        count = ctx.store.get("reports", 0) + 1
        ctx.store.set("reports", count)
        ctx.post_message(event.data.get("channel_id", "C_GENERAL"), "Report received. Thank you.")
        ctx.log("Report acknowledged")
''',
    },
]


def require_demo(user=None):
    if not getattr(settings, "POLICYKIT_LOCAL_DEMO", False):
        raise PermissionDenied("The local demo is disabled")
    if user is not None and getattr(user.community, "team_id", None) != TEAM_ID:
        raise PermissionDenied("Local replay is only available in the demo community")


class LocalDemoAdapter(script_runtime.PlatformAdapter):
    def __init__(self):
        self.messages = []
        self.actions = []
        self.channels = []

    @classmethod
    def action_classes(cls):
        return script_runtime.SlackPlatformAdapter.action_classes()

    def get_channels(self):
        made = [SimpleNamespace(id=c["id"], name=c["name"]) for c in self.channels]
        return [
            SimpleNamespace(id="C_GENERAL", name="general"),
            SimpleNamespace(id="C_REPORTS", name="reports"),
        ] + made

    def get_user(self, user_id):
        return SimpleNamespace(id=user_id, roles=["Community member"])

    def get_message_reactions(self, channel_id, timestamp):
        return []

    def post_message(self, target_id, text, blocks=None, thread_id=None):
        timestamp = str(timezone.now().timestamp())
        self.messages.append({
            "channel": target_id, "text": text, "timestamp": timestamp,
            "blocks": blocks or [],
        })
        return timestamp

    def create_channel(self, name, members=(), private=True):
        channel = {"id": f"C_{name.upper()}", "name": name}
        self.channels.append({**channel, "private": private, "members": list(members)})
        return channel

    def execute_action(self, action):
        self.actions.append({"type": action.action_type, "parameters": {
            key: getattr(action, key) for key in action.EXECUTE_PARAMETERS
        }})


def replay_event(user, policy, text, channel="C_GENERAL"):
    require_demo(user)
    if not isinstance(policy, Policy) or not policy.is_active:
        raise ValueError("Select an active script policy")
    adapter = LocalDemoAdapter()
    event = SimpleNamespace(type="message_posted", actor_id=user.username,
                            timestamp=timezone.now().timestamp(),
                            data={"text": text, "channel_id": channel})
    handlers = script_runtime.dispatch_event(policy, event, platform=adapter)
    run = policy.runs.order_by("-created_at").first()
    result = {"status": run.status if run else "handled", "handlers": handlers, "messages": adapter.messages,
              "actions": adapter.actions, "store": {key: StateStore(policy).get(key) for key in StateStore(policy).keys()},
              "run_id": str(run.pk) if run else None}
    DemoEvent.objects.create(community=policy.community, policy=policy,
                             event={"type": event.type, "data": event.data}, result=result)
    return result
