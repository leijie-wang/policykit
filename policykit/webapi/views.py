import ast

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
from webapi.models import PolicyAuthoringState
from coding_agent.authoring.schema import validate_state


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
                                   "name": user.community.community.community_name,
                                   "platform": user.community.platform}})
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
        data["authoring"] = PolicyAuthoringState.objects.filter(policy=policy).values_list("data", flat=True).first()
        if isinstance(policy, GeneratedPolicy):
            data.update({"script_code": policy.script_code, "initialized": policy.initialized,
                         "handlers": policy.handler_registry,
                         "store": dict(policy.store_entries.values_list("key", "value"))})
        else:
            data["code_blocks"] = {stage: getattr(policy, stage) for stage in
                                   ("filter", "initialize", "check", "notify", "success", "fail")}
    return data


def draft_fields(data):
    if set(data) - {"name", "description", "kind", "script_code", "authoring"}:
        raise ValidationError("Only name, description, kind, script code, and authoring draft may be changed")
    name = data.get("name", "")
    description = data.get("description", "")
    code = data.get("script_code", "")
    kind = data.get("kind", BasePolicy.PLATFORM)
    if "authoring" in data:
        validate_state(data["authoring"])
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValidationError("Enter a policy name of 1–100 characters")
    if not isinstance(description, str) or len(description) > 10000:
        raise ValidationError("Description must be at most 10,000 characters")
    if kind not in dict(BasePolicy.POLICY_KIND):
        raise ValidationError("Choose a valid policy kind")
    if not isinstance(code, str) or not code.strip() or len(code) > 100000:
        raise ValidationError("Enter script code of 1–100,000 characters")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ValidationError(f"Python syntax error on line {exc.lineno}: {exc.msg}") from exc
    if not any(isinstance(node, ast.FunctionDef) and node.name == "setup" for node in tree.body):
        raise ValidationError("The script needs a setup(ctx) function")
    return {"name": name.strip(), "description": description, "kind": kind, "script_code": code}


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def policies(request):
    if request.method == "POST":
        require_admin(request)
        # Saving a draft must never execute setup or contact a platform.
        policy = GeneratedPolicy.objects.create(community=community_for(request),
                                                is_active=False, initialized=False,
                                                **draft_fields(request.data))
        if "authoring" in request.data:
            PolicyAuthoringState.objects.create(policy=policy, data=request.data["authoring"])
        return Response(policy_data(policy, detail=True), status=201)
    return Response([policy_data(p) for p in BasePolicy.objects.filter(community=community_for(request)).order_by("name")])


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def policy_detail(request, policy_id):
    policy = get_object_or_404(BasePolicy, pk=policy_id, community=community_for(request))
    if request.method == "PUT":
        require_admin(request)
        if not isinstance(policy, GeneratedPolicy) or policy.initialized or policy.is_active:
            raise ValidationError("Only an uninstalled bot-script draft can be edited here")
        for key, value in draft_fields(request.data).items():
            setattr(policy, key, value)
        policy.save()
        if "authoring" in request.data:
            PolicyAuthoringState.objects.update_or_create(policy=policy, defaults={"data": request.data["authoring"]})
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
    if operation == "recover" and isinstance(policy, GeneratedPolicy) and not policy.initialized:
        raise ValidationError("This draft must be installed before it can be activated")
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
