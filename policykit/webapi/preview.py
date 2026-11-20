"""Read-only sample activity for local visual review; never persisted or dispatched."""
from datetime import timedelta
from django.conf import settings
from django.utils import timezone


def sample_runs():
    if not getattr(settings, "POLICYKIT_PREVIEW_ACTIVITY", False):
        return []
    examples = [
        ("Message review", "completed"),
        ("Two-round election", "completed"),
        ("Report review", "paused"),
        ("Scheduled reminder", "error"),
    ]
    return [
        {
            "id": f"sample-run-{i}",
            "is_preview": True,
            "status": status,
            "created_at": (timezone.now() - timedelta(hours=i * 3)).isoformat(),
            "policy_id": None,
            "policy_name": name,
            "revision": 1,
        }
        for i, (name, status) in enumerate(examples, 1)
    ]


def sample_logs():
    return [
        {
            "id": item["id"],
            "is_preview": True,
            "create_datetime": item["created_at"],
            "level": 10,
            "action": "Sample event",
            "policy": item["policy_name"],
            "msg": f"Sample run {item['status']}",
        }
        for item in sample_runs()
    ]
