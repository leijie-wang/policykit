"""Local test fixtures and an explicit adapter that makes no platform requests."""
import logging
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from policyengine import script_runtime
from policyengine.models import GeneratedPolicy, Proposal, WebhookTriggerAction
from webapi.models import DemoEvent

TEAM_ID = "POLICYKIT_LOCAL_DEMO"
USERNAME = "policykit-demo-admin"

SAMPLE_POLICIES = [
    {
        "name": "Message review",
        "description": "Reject messages containing spam; approve other messages. Local events only.",
        "script_code": '''def setup(ctx):
    ctx.on("message_posted", review_message)

def review_message(event, ctx):
    text = event.data.get("text", "")
    ctx.store.set("last_message", text)
    if "spam" in text.lower():
        ctx.log("Message rejected by the spam rule")
        ctx.reject()
    else:
        ctx.approve()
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
    ctx.approve()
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

    @classmethod
    def action_classes(cls):
        return script_runtime.SlackPlatformAdapter.action_classes()

    def get_channels(self):
        return [SimpleNamespace(id="C_GENERAL", name="general"), SimpleNamespace(id="C_REPORTS", name="reports")]

    def get_user(self, user_id):
        return SimpleNamespace(id=user_id, roles=["Community member"])

    def get_message_reactions(self, channel_id, timestamp):
        return []

    def post_message(self, target_id, text):
        timestamp = str(timezone.now().timestamp())
        self.messages.append({"channel": target_id, "text": text, "timestamp": timestamp})
        return timestamp

    def execute_action(self, action):
        self.actions.append({"type": action.action_type, "parameters": {
            key: getattr(action, key) for key in action.EXECUTE_PARAMETERS
        }})


def replay_event(user, policy, text, channel="C_GENERAL"):
    require_demo(user)
    if not isinstance(policy, GeneratedPolicy) or not policy.is_active:
        raise ValueError("Select an active script policy")
    adapter = LocalDemoAdapter()
    event = SimpleNamespace(type="message_posted", actor_id=user.username,
                            timestamp=timezone.now().timestamp(),
                            data={"text": text, "channel_id": channel})
    # A trigger cannot perform Slack execute/revert calls when approve/reject is
    # used. All explicit platform calls go through the local adapter above.
    action = WebhookTriggerAction.objects.create(community=user.community, initiator=user,
                                                 event_type="local.message_posted", data=event.data)
    proposal = Proposal.objects.create(policy=policy, action=action, status=Proposal.PROPOSED)
    log = logging.LoggerAdapter(logging.getLogger("db"), {"community": user.community.community, "proposal": proposal})
    handlers = script_runtime.dispatch_event(policy, event, platform=adapter, proposal=proposal,
                                            evaluation_context=SimpleNamespace(logger=log))
    proposal.refresh_from_db()
    result = {"status": proposal.status, "handlers": handlers, "messages": adapter.messages,
              "actions": adapter.actions, "store": dict(policy.store_entries.values_list("key", "value")),
              "proposal_id": proposal.pk}
    DemoEvent.objects.create(community=policy.community, policy=policy, proposal=proposal,
                             event={"type": event.type, "data": event.data}, result=result)
    return result
