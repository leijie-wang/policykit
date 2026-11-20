"""JSON interfaces for community management formerly rendered by Django."""
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user
from django.db import transaction
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from policyengine import utils
from policyengine.models import Community, CommunityRole, GovernableActionForm, Proposal
from webapi.views import community_for


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def roles(request):
    from constitution.models import PolicykitAddRole, PolicykitEditRole, PolicykitDeleteRole
    community = community_for(request)
    platforms = [c.platform for c in community.get_platform_communities()] + ["constitution"]
    permissions = utils.get_all_permissions(platforms)
    if request.method == "GET":
        return Response({"roles": [{"id": role.pk, "name": role.role_name, "description": role.description,
                                    "is_base_role": role.is_base_role,
                                    "permissions": list(role.permissions.values_list("pk", flat=True))}
                                   for role in community.get_roles()],
                         "permissions": list(permissions.values("id", "name"))})
    operation = request.data.get("operation", "add")
    if operation not in ("add", "change", "remove"):
        raise ValidationError("Unknown role operation")
    role = None
    if operation != "add":
        role = get_object_or_404(CommunityRole, pk=request.data.get("id"), community=community)
        if operation == "remove" and role.is_base_role:
            raise ValidationError("The community's base role cannot be removed")
    cls = {"add": PolicykitAddRole, "change": PolicykitEditRole, "remove": PolicykitDeleteRole}[operation]
    user = get_user(request)
    action = cls(community=user.constitution_community, initiator=user)
    if role:
        action.role = role
    if operation != "remove":
        name = request.data.get("name", "")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 300:
            raise ValidationError("A role name of 1–300 characters is required")
        permission_ids = request.data.get("permissions", [])
        if not isinstance(permission_ids, list) or any(type(pk) is not int for pk in permission_ids):
            raise ValidationError("Permissions must be a list of IDs")
        selected = permissions.filter(pk__in=permission_ids)
        if selected.count() != len(set(permission_ids)):
            raise ValidationError("A permission is not available to this community")
        action.name = name.strip()
        action.description = request.data.get("description", "")
        action.save(evaluate_action=False)
        action.permissions.set(selected)
    action.save(evaluate_action=True)
    return Response({"action_id": action.pk, "status": "proposed"}, status=201)


def available_actions(community):
    return {platform.platform: [cls for cls in utils.get_action_classes(platform.platform)
                                if getattr(cls, "EXECUTE_PARAMETERS", None)]
            for platform in community.get_platform_communities()}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def actions(request):
    result = []
    for platform, classes in available_actions(community_for(request)).items():
        for cls in classes:
            form = modelform_factory(cls, form=GovernableActionForm, fields=cls.EXECUTE_PARAMETERS)()
            result.append({"platform": platform, "type": cls._meta.model_name,
                           "name": getattr(cls, "ACTION_NAME", cls._meta.verbose_name.title()),
                           "fields": [{"name": name, "label": field.label, "required": field.required,
                                       "help_text": str(field.help_text)} for name, field in form.fields.items()]})
    return Response({"actions": result, "local_demo": settings.POLICYKIT_LOCAL_DEMO})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def propose_action(request, platform, action_type):
    if settings.POLICYKIT_LOCAL_DEMO:
        raise ValidationError("Use local policy replay in the playground. No live platform is connected.")
    community = community_for(request)
    classes = available_actions(community).get(platform, [])
    cls = next((cls for cls in classes if cls._meta.model_name == action_type), None)
    if cls is None:
        raise ValidationError("This action is not available to the community")
    form = modelform_factory(cls, form=GovernableActionForm, fields=cls.EXECUTE_PARAMETERS)(request.data)
    if not form.is_valid():
        raise ValidationError(form.errors)
    action = form.save(commit=False)
    user = get_user(request)
    if user.community.platform != platform:
        raise PermissionDenied("Sign in through this action's platform to propose it")
    action.community = user.community
    action.initiator = user
    action.save()
    from policyengine.models import ActionRequest
    decision = ActionRequest.objects.filter(action=action).first()
    return Response({"action_id": action.pk, "request_id": decision.pk if decision else None,
                     "status": decision.status if decision else "executed"}, status=201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def integrations(request):
    from policyengine.integration_data import integration_data
    from policyengine.metagov_app import metagov
    community = community_for(request)
    plugins = metagov.get_community(community.metagov_slug).plugins.all() if community.metagov_slug else []
    installed = {plugin.name: plugin for plugin in plugins}
    catalog = []
    for name, info in integration_data.items():
        try:
            metadata = metagov.get_plugin_metadata(name)
        except (KeyError, ValueError):
            continue
        catalog.append({"name": name, "description": info.get("description", ""),
                        "enabled": name in installed, "id": installed[name].pk if name in installed else None,
                        "auth_type": metadata.get("auth_type"), "schema": metadata.get("schemas", {}).get("config", {})})
    return Response({"integrations": catalog, "local_demo": settings.POLICYKIT_LOCAL_DEMO,
                     "can_add": get_user(request).has_perm("constitution.can_add_integration"),
                     "can_remove": get_user(request).has_perm("constitution.can_remove_integration")})


@api_view(["GET", "POST", "DELETE"])
@permission_classes([IsAuthenticated])
def integration(request, name):
    from policyengine.integration_data import integration_data
    from policyengine.metagov_app import metagov, metagov_handler
    if settings.POLICYKIT_LOCAL_DEMO:
        raise ValidationError("The playground has no live integration credentials")
    if name not in integration_data:
        raise ValidationError("Unknown integration")
    user = get_user(request)
    permission = "constitution.can_remove_integration" if request.method == "DELETE" else "constitution.can_add_integration"
    if not user.has_perm(permission):
        raise PermissionDenied("Integration administrator permission is required")
    community = community_for(request)
    metadata = metagov.get_plugin_metadata(name)
    if request.method == "GET":
        if metadata.get("auth_type") != "oauth":
            raise ValidationError("This integration uses a configuration form")
        return metagov_handler.handle_oauth_authorize(
            request._request, plugin_name=name, redirect_uri=f"{settings.SERVER_URL}/{name}/install",
            community_slug=community.metagov_slug,
        )
    mg_community = metagov.get_community(community.metagov_slug)
    if request.method == "DELETE":
        plugin_id = request.data.get("id")
        plugin = mg_community.plugins.filter(pk=plugin_id, name=name).first()
        if not plugin:
            raise ValidationError("Integration not found in this community")
        platform_id = plugin.community_platform_id
        mg_community.disable_plugin(name, id=plugin_id)
        platform = community.get_platform_community(name)
        if platform and str(platform.team_id) == str(platform_id):
            platform.delete()
        return Response({"success": True})
    if metadata.get("auth_type") == "oauth":
        raise ValidationError("Use the platform's authorization flow")
    config = request.data.get("config", {})
    if not isinstance(config, dict):
        raise ValidationError("Configuration must be an object")
    try:
        import jsonschema
        jsonschema.validate(config, metadata.get("schemas", {}).get("config", {}))
    except jsonschema.ValidationError as exc:
        raise ValidationError("The configuration does not match this integration's schema") from exc
    plugin = mg_community.enable_plugin(name, config)
    from django.apps import apps
    cls = apps.get_app_config(name).get_model(f"{name}community")
    cls.objects.get_or_create(community=community, team_id=plugin.community_platform_id,
                             defaults={"community_name": plugin.community_platform_id})
    return Response({"success": True}, status=201)


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@transaction.atomic
def onboarding(request):
    if request.method == "POST":
        SessionAuthentication().enforce_csrf(request)
    # The install callback stores the authorized target in the session; the
    # browser cannot choose another community by sending a different ID.
    community_id = request.session.get("starterkit_init_community_id")
    if not community_id:
        raise PermissionDenied("Complete platform installation before choosing a starter kit")
    root = Path(settings.BASE_DIR) / "starterkits"
    kits = {}
    for path in root.glob("*.json"):
        data = json.loads(path.read_text())
        if not data.get("disabled") and "roles" in data:
            kits[path.stem] = data
    if request.method == "GET":
        return Response([{ "id": key, "name": kit["name"], "description": kit.get("description", "") }
                         for key, kit in kits.items()])
    kit = kits.get(request.data.get("kit"))
    if not kit:
        raise ValidationError("Choose an available starter kit")
    utils.initialize_starterkit_inner(get_object_or_404(Community, pk=community_id), kit,
                                     creator_username=request.session.get("starterkit_init_creator_username"))
    del request.session["starterkit_init_community_id"]
    request.session.pop("starterkit_init_creator_username", None)
    return Response({"success": True})


@api_view(["GET"])
@permission_classes([AllowAny])
def connection_choices(request, platform):
    if platform not in ("reddit", "discord"):
        raise ValidationError("Unknown platform")
    choices = request.session.get(f"{platform}_connection_choices")
    if not choices:
        raise PermissionDenied("Complete platform authorization first")
    return Response({"choices": choices})
