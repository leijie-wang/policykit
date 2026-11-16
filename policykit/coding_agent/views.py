import json
from pathlib import Path

from django.contrib.auth import get_user
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from coding_agent.models import AgentRun
from coding_agent.runner import capabilities
from coding_agent.tasks import enqueue, expire_stale_runs
from policyengine.models import Community


class AgentUnavailable(APIException):
    status_code = 503


def run_data(run):
    return {
        "id": str(run.pk),
        "mode": run.mode,
        "policy_text": run.policy_text,
        "status": run.status,
        "created_at": run.created_at,
        "result": run.result,
    }


def validate_request(data):
    if not isinstance(data, dict) or set(data) - {
        "mode",
        "policy_text",
        "script",
        "scenarios",
    }:
        raise ValidationError(
            "Only policy text, mode, script, and scenarios may be submitted"
        )
    mode, text = data.get("mode", "supplied"), data.get("policy_text", "")
    if (
        mode not in ("supplied", "generate")
        or not isinstance(text, str)
        or not 1 <= len(text.strip()) <= 10000
    ):
        raise ValidationError("A valid mode and policy description are required")
    script, scenarios = data.get("script", ""), data.get("scenarios", [])
    if mode == "supplied":
        if not isinstance(script, str) or not script.strip() or len(script) > 100000:
            raise ValidationError(
                "A supplied script is required (maximum 100,000 characters)"
            )
        if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 50:
            raise ValidationError("Supply between 1 and 50 scenarios")
        if any(
            not isinstance(s, dict)
            or not s.get("name")
            or not isinstance(s.get("assertions"), list)
            or not s["assertions"]
            for s in scenarios
        ):
            raise ValidationError("Each scenario needs a name and assertions")
    else:
        script, scenarios = "", []
    return {
        "mode": mode,
        "policy_text": text,
        "script_code": script,
        "scenarios": scenarios,
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def examples(request):
    return Response(
        [
            json.loads(path.read_text())
            for path in sorted(Path(__file__).with_name("examples").glob("*.json"))
        ]
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def health(request):
    return Response(capabilities())


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def runs(request):
    user = get_user(request)
    community = user.community.community
    expire_stale_runs(community)
    if request.method == "GET":
        return Response(
            [
                run_data(run)
                for run in AgentRun.objects.filter(community=community).order_by(
                    "-created_at"
                )[:50]
            ]
        )
    if not user.is_community_admin:
        raise PermissionDenied("Community administrator access is required")
    payload = validate_request(request.data)
    available = capabilities()
    if payload["mode"] == "generate" and not available["live_generation"]:
        raise ValidationError("Live generation is disabled in backend configuration")
    if not available["source_available"]:
        raise AgentUnavailable(
            "The temporary sandbox runner is unavailable. Configure POLICYKIT_SANDBOX_SOURCE."
        )
    Community.objects.select_for_update().get(pk=community.pk)
    if (
        AgentRun.objects.filter(
            community=community, status__in=["queued", "running"]
        ).count()
        >= 4
    ):
        return Response(
            {"detail": "The coding agent is busy. Try again after a run completes."},
            status=429,
        )
    run = AgentRun.objects.create(community=community, creator=user, **payload)
    transaction.on_commit(lambda: enqueue(run.pk))
    return Response(run_data(run), status=202)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def detail(request, run_id):
    community = get_user(request).community.community
    expire_stale_runs(community)
    return Response(
        run_data(get_object_or_404(AgentRun, pk=run_id, community=community))
    )
