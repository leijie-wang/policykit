"""Read-only sample activity for local visual review; never persisted or dispatched."""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone


def sample_proposals():
    if not getattr(settings, "POLICYKIT_PREVIEW_ACTIVITY", False):
        return []
    examples = [
        ("Invite User to Channel", "All Platform Actions Pass", "passed", ""),
        ("Post Message", "Message review", "passed", "Alex Morgan"),
        ("Post Message", "Message review", "failed", "Sam Rivera"),
        ("Add Community Document", "Community approval", "passed", "Jordan Lee"),
    ]
    return [{"id": -i, "is_preview": True, "status": status,
             "proposal_time": (timezone.now() - timedelta(hours=i * 3)).isoformat(),
             "is_vote_closed": True,
             "action": {"id": -i, "action_type": "sample", "description": action},
             "policy": {"id": -i, "name": policy, "description": ""},
             "initiator": {"id": -i, "readable_name": initiator}}
            for i, (action, policy, status, initiator) in enumerate(examples, 1)]


def sample_logs():
    return [{"id": item["id"], "is_preview": True,
             "create_datetime": item["proposal_time"], "level": 10,
             "action": item["action"]["description"], "policy": item["policy"]["name"],
             "msg": f"Evaluating sample proposal {abs(item['id'])}, check returned {item['status'].upper()}"}
            for item in sample_proposals()]
