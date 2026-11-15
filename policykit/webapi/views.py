import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user, login, logout
from django.db import transaction
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from policyengine.models import BasePolicy, GeneratedPolicy, Policy
from webapi.agent_client import call_agent
from webapi.models import AgentRun


def community_for(request):
    return get_user(request).community.community


def require_admin(request):
    if not get_user(request).is_community_admin:
        raise PermissionDenied("Community administrator access is required")


@api_view(["GET"])
@permission_classes([AllowAny])
def session(request):
    user = get_user(request)
    data = {"authenticated": user.is_authenticated, "csrf_token": get_token(request),
            "local_demo": settings.POLICYKIT_LOCAL_DEMO}
    if user.is_authenticated:
        data.update({"user": {"id": user.pk, "name": user.readable_name or user.username,
                              "is_admin": user.is_community_admin},
                     "community": {"id": user.community.community_id,
                                   "name": user.community.community.community_name}})
    return Response(data)


@api_view(["POST"])
@permission_classes([AllowAny])
def demo_login(request):
    # DRF enforces CSRF only for authenticated sessions by default; login must
    # enforce it for anonymous requests too.
    SessionAuthentication().enforce_csrf(request)
    from integrations.slack.models import SlackCommunity, SlackUser
    from webapi.demo import require_demo, TEAM_ID, USERNAME
    require_demo()
    platform = get_object_or_404(SlackCommunity, team_id=TEAM_ID)
    user = get_object_or_404(SlackUser, username=USERNAME, community=platform)
    login(request, user, backend="integrations.slack.auth_backends.SlackBackend")
    return Response({"success": True})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def sign_out(request):
    logout(request)
    return Response({"success": True})


def policy_data(policy, detail=False):
    data = {"id": policy.pk, "name": policy.name, "description": policy.description,
            "kind": policy.kind, "is_active": policy.is_active,
            "runtime": "policykit-script-v1" if isinstance(policy, GeneratedPolicy) else "staged",
            "modified_at": policy.modified_at}
    if detail:
        if isinstance(policy, GeneratedPolicy):
            data.update({"script_code": policy.script_code, "initialized": policy.initialized,
                         "handlers": policy.handler_registry,
                         "store": dict(policy.store_entries.values_list("key", "value"))})
        else:
            data["code_blocks"] = {stage: getattr(policy, stage) for stage in
                                   ("filter", "initialize", "check", "notify", "success", "fail")}
    return data


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def policies(request):
    return Response([policy_data(p) for p in BasePolicy.objects.filter(community=community_for(request)).order_by("name")])


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def policy_detail(request, policy_id):
    policy = get_object_or_404(BasePolicy, pk=policy_id, community=community_for(request))
    return Response(policy_data(policy, detail=True))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def policy_lifecycle(request, policy_id):
    from constitution import models
    policy = get_object_or_404(BasePolicy, pk=policy_id, community=community_for(request))
    operation = request.data.get("operation")
    if operation not in ("remove", "recover"):
        raise ValidationError("Choose remove or recover")
    action_cls = getattr(models, f"Policykit{operation.capitalize()}{policy.kind.capitalize()}Policy")
    user = get_user(request)
    action = action_cls(policy=policy, community=user.constitution_community, initiator=user)
    action.save()
    return Response({"action_id": action.pk, "status": "proposed"}, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def demo_event(request):
    from webapi.demo import replay_event
    require_admin(request)
    policy = get_object_or_404(GeneratedPolicy, pk=request.data.get("policy_id"), community=community_for(request))
    text = request.data.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 10000:
        raise ValidationError("Enter a message of 1–10,000 characters")
    try:
        return Response(replay_event(get_user(request), policy, text))
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def agent_examples(request):
    root = Path(settings.BASE_DIR).parent / "agent/examples"
    return Response([json.loads(path.read_text()) for path in sorted(root.glob("*.json"))])


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def agent_health(request):
    return Response(call_agent("GET", "/health"))


def run_data(run):
    return {"id": str(run.pk), "mode": run.mode, "policy_text": run.policy_text,
            "status": run.status, "created_at": run.created_at, "result": run.result}


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def agent_runs(request):
    community = community_for(request)
    if request.method == "GET":
        return Response([run_data(run) for run in AgentRun.objects.filter(community=community).order_by("-created_at")[:50]])
    require_admin(request)
    allowed = {"mode", "policy_text", "script", "scenarios"}
    if set(request.data) - allowed:
        raise ValidationError("Only policy text, mode, script, and scenarios may be submitted")
    mode = request.data.get("mode", "supplied")
    policy_text = request.data.get("policy_text", "")
    if mode not in ("supplied", "generate") or not isinstance(policy_text, str) or not 1 <= len(policy_text) <= 10000:
        raise ValidationError("A valid mode and policy description are required")
    if mode == "supplied":
        script = request.data.get("script")
        scenarios = request.data.get("scenarios")
        if not isinstance(script, str) or not script.strip() or len(script) > 100000:
            raise ValidationError("A supplied script is required (maximum 100,000 characters)")
        if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 50:
            raise ValidationError("Supply between 1 and 50 scenarios")
        if any(not isinstance(s, dict) or not s.get("name") or not s.get("assertions") for s in scenarios):
            raise ValidationError("Each scenario needs a name and assertions")
    upstream = call_agent("POST", "/runs", {"mode": mode, "policy_text": policy_text,
                         "script": request.data.get("script", ""), "scenarios": request.data.get("scenarios", [])})
    run = AgentRun.objects.create(community=community, creator=get_user(request), mode=mode,
                                 policy_text=policy_text, upstream_id=upstream["id"], status=upstream["status"])
    return Response(run_data(run), status=202)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def agent_run(request, run_id):
    run = get_object_or_404(AgentRun, pk=run_id, community=community_for(request))
    if run.status in ("queued", "running"):
        result = call_agent("GET", f"/runs/{run.upstream_id}")
        run.status = result["status"]
        run.result = result
        run.save(update_fields=["status", "result", "updated_at"])
    return Response(run_data(run))


def frontend_redirect(request, path=""):
    """Compatibility for bookmarks and OAuth callbacks; HTML belongs to React."""
    return redirect(settings.POLICYKIT_FRONTEND_URL.rstrip("/") + "/" + path)


def legacy_frontend(request, path=""):
    routes = {"roleusers": "members", "roleeditor": "members", "selectrole": "members",
              "selectpolicy": "policies", "policy": "policies", "editor": "policies",
              "logs": "logs", "settings": "settings", "actions": "actions"}
    page = path.strip("/").split("/")[0]
    target = routes.get(page, "")
    if page in ("policy", "editor") and request.GET.get("policy", "").isdigit():
        target = f"policies/{int(request.GET['policy'])}"
    return frontend_redirect(request, target)
