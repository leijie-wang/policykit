import html
import json
import logging
import os


from django.conf import settings
from django.contrib.auth import authenticate, get_user, login
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import Permission
from django.http import (Http404, HttpResponse, HttpResponseBadRequest,
                         JsonResponse)
from django.http.response import HttpResponseServerError
from django.shortcuts import redirect

import policyengine.utils as Utils
from policyengine.integration_data import integration_data
from policyengine.linter import _lint_check
from policyengine.metagov_app import metagov, metagov_handler
from policyengine.utils import INTEGRATION_ADMIN_ROLE_NAME
from policykit.auth_errors import oauth_error_redirect


logger = logging.getLogger(__name__)


def authorize_platform(request):
    """
    Authorize endpoint for installing & logging into Metagov-backed platforms.
    The "type" parameter indicates whether it is a user login or an installation.
    """
    platform = request.GET.get('platform')
    req_type = request.GET.get('type', 'app')
    redirect_uri = request.GET.get('redirect_uri')

    # By default, user login redirects to `/authenticate_user` endpoint for django authentication.
    # By default, app installtion redirects to `/<platform>/install` endpoint for install completion (e.g. creating the SlackCommunity).
    if redirect_uri is None:
        redirect_uri = f"{settings.SERVER_URL}/authenticate_user" if req_type == "user" else f"{settings.SERVER_URL}/{platform}/install"

    # This returns a redirect to the platform's oauth server (e.g.  https://slack.com/oauth/v2/authorize)
    # which will prompt the user to confirm. After that, it will navigate to the specified redirect_uri.
    return metagov_handler.handle_oauth_authorize(
        request,
        plugin_name=platform,
        redirect_uri=redirect_uri,
        type=req_type
    )

def authenticate_user(request):
    """
    Django authentication endpoint. This gets invoked after the platform oauth flow has successfully completed.
    """
    if request.GET.get("error"):
        return oauth_error_redirect(request.GET["error"])

    # Django chooses which auth backend to use (SlackBackend, DiscordBackend, etc)
    user = authenticate(request)
    if user:
        login(request, user)
        return redirect("/main")

    return oauth_error_redirect(getattr(request, "authentication_error", None))

def logout(request):
    from django.contrib.auth import logout
    logout(request)
    return redirect('/login')


@login_required
@permission_required("constitution.can_add_integration", raise_exception=True)
def enable_integration(request, integration):
    """
    API Endpoint to enable a Metagov Plugin. This gets called on config form submission from JS.
    This is the default implementation; platforms with PolicyKit integrations may override it.
    """
    user = get_user(request)
    community = user.community.community

    config = json.loads(request.body)
    logger.debug(f"Enabling {integration} with config {config} for {community}")
    plugin = metagov.get_community(community.metagov_slug).enable_plugin(integration, config)

    # Create the corresponding CommunityPlatform instance
    from django.apps import apps
    cls =  apps.get_app_config(integration).get_model(f"{integration}community")
    cp,created = cls.objects.get_or_create(
        community=community,
        team_id=plugin.community_platform_id,
        defaults={"community_name": plugin.community_platform_id}
    )
    logger.debug(f"CommunityPlatform '{cp.platform} {cp}' {'created' if created else 'already exists'}")

    return HttpResponse()


@login_required
@permission_required("constitution.can_remove_integration", raise_exception=True)
def disable_integration(request, integration):
    """
    API Endpoint to disable a Metagov plugin (navigated to from Settings page).
    This is the default implementation; platforms with PolicyKit integrations may override it.
    """
    id = int(request.GET.get("id")) # id of the plugin
    user = get_user(request)
    community = user.community.community
    logger.debug(f"Deleting plugin {integration} {id} for community {community}")

    # Delete the Metagov Plugin
    metagov.get_community(community.metagov_slug).disable_plugin(integration, id=id)

    # Delete the PlatformCommunity
    community_platform = community.get_platform_community(name=integration)
    if community_platform:
        community_platform.delete()

    return redirect("/main/settings")


@login_required
def get_autocompletes(request):
    user = request.user
    community = user.community.community
    action_types = request.GET.get("action_types").split(",")
    if not action_types or len(action_types) == 1 and not action_types[0]:
        action_types = None
    autocompletes = Utils.get_autocompletes(community, action_types=action_types)
    return JsonResponse({'autocompletes': autocompletes})

@login_required
def error_check(request):
    """
    Takes a request object containing Python code data. Calls _lint_check(code)
    to check provided Python code for errors.
    Returns a JSON response containing the output and errors from linting.
    """
    data = json.loads(request.body)
    code = data['code']
    function_name = data['function_name']
    errors = _lint_check(code, function_name)
    return JsonResponse({'errors': errors})


@login_required
def policy_action_save(request):
    from constitution.models import (ActionType, PolicyActionKind,
                                     PolicykitAddConstitutionPolicy,
                                     PolicykitAddPlatformPolicy,
                                     PolicykitAddTriggerPolicy,
                                     PolicykitChangeConstitutionPolicy,
                                     PolicykitChangePlatformPolicy,
                                     PolicykitChangeTriggerPolicy)

    from policyengine.models import BasePolicy, Policy

    data = json.loads(request.body)
    user = get_user(request)

    action = None
    operation = data['operation']
    kind = data['type'].lower()

    if kind not in [PolicyActionKind.PLATFORM, PolicyActionKind.CONSTITUTION, PolicyActionKind.TRIGGER]:
        raise Http404("Policy does not exist")

    if operation == "Add":
        if kind == PolicyActionKind.CONSTITUTION:
            action = PolicykitAddConstitutionPolicy()
        elif kind == PolicyActionKind.PLATFORM:
            action = PolicykitAddPlatformPolicy()
        elif kind == PolicyActionKind.TRIGGER:
            action = PolicykitAddTriggerPolicy()
        # action.is_bundled = data.get('is_bundled', False)

    elif operation == "Change":
        if kind == PolicyActionKind.CONSTITUTION:
            action = PolicykitChangeConstitutionPolicy()
        elif kind == PolicyActionKind.PLATFORM:
            action = PolicykitChangePlatformPolicy()
        elif kind == PolicyActionKind.TRIGGER:
            action = PolicykitChangeTriggerPolicy()

        community = user.community.community

        try:
            action.policy = BasePolicy.objects.get(pk=data['policy'], community=community)
        except BasePolicy.DoesNotExist:
            raise Http404("Policy does not exist")

    else:
        raise Http404("Policy does not exist")


    action.community = user.constitution_community
    action.initiator = user
    action.name = data['name']
    action.description = data.get('description', None)
    action.filter = data['filter']
    action.initialize = data['initialize']
    action.check = data['check']
    action.notify = data['notify']
    action.success = data['success']
    action.fail = data['fail']

    if not data["name"]:
        return HttpResponseBadRequest("Enter a name.")
    if len(data["action_types"]) < 1:
        if action and hasattr(action, "policy") and action.policy.action_types.count() == 0 and kind != PolicyActionKind.TRIGGER:
            pass # the policy already had no action types, so it's a base policy. ignore
        else:
            return HttpResponseBadRequest("Select one or more action types.")

    try:
        action.save(evaluate_action=False)
    except Exception as e:
        logger.error(f"Error saving policy: {e}")
        return HttpResponseServerError()

    action_types = [ActionType.objects.get_or_create(codename=codename)[0] for codename in data["action_types"]]
    action.action_types.set(action_types)

    if "variables" in data:
        action.variables = data["variables"]

        try:
            action.parse_policy_variables(validate=True, save=False)
        except Exception as e:
            return HttpResponseBadRequest(e)

    try:
        action.save(evaluate_action=True)
    except Exception as e:
        logger.error(f"Error evaluating policy: {e}")
        return HttpResponseServerError()

    return HttpResponse()

@login_required
def policy_action_remove(request):
    from constitution.models import (PolicykitRemoveConstitutionPolicy,
                                     PolicykitRemovePlatformPolicy,
                                     PolicykitRemoveTriggerPolicy)

    from policyengine.models import BasePolicy, Policy

    data = json.loads(request.body)
    user = get_user(request)

    action = None
    try:
        policy = BasePolicy.objects.get(pk=data['policy'], community=user.community.community)
    except BasePolicy.DoesNotExist:
        raise Http404("Policy does not exist")

    if policy.kind == Policy.CONSTITUTION:
        action = PolicykitRemoveConstitutionPolicy()
    elif policy.kind == Policy.PLATFORM:
        action = PolicykitRemovePlatformPolicy()
    elif policy.kind == Policy.TRIGGER:
        action = PolicykitRemoveTriggerPolicy()
    else:
        return HttpResponseBadRequest()

    action.policy = policy
    action.community = user.constitution_community
    action.initiator = user
    action.save()

    return JsonResponse({"status": "success", "action": action.pk})

@login_required
def policy_action_recover(request):
    from constitution.models import (PolicykitRecoverConstitutionPolicy,
                                     PolicykitRecoverPlatformPolicy,
                                     PolicykitRecoverTriggerPolicy)

    from policyengine.models import BasePolicy, Policy

    data = json.loads(request.body)
    user = get_user(request)

    action = None
    try:
        policy = BasePolicy.objects.get(pk=data['policy'], community=user.community.community)
    except BasePolicy.DoesNotExist:
        raise Http404("Policy does not exist")

    if policy.kind == Policy.CONSTITUTION:
        action = PolicykitRecoverConstitutionPolicy()
    elif policy.kind == Policy.PLATFORM:
        action = PolicykitRecoverPlatformPolicy()
    elif policy.kind == Policy.TRIGGER:
        action = PolicykitRecoverTriggerPolicy()
    else:
        return HttpResponseBadRequest(f"Unrecognized policy kind: {policy.kind}")

    action.policy = policy
    action.community = user.constitution_community
    action.initiator = user
    action.save()

    return HttpResponse()

@login_required
def role_action_save(request):
    from constitution.models import PolicykitAddRole, PolicykitEditRole

    from policyengine.models import CommunityRole

    data = json.loads(request.body)
    user = get_user(request)

    action = None
    if data['operation'] == 'Add':
        action = PolicykitAddRole()
    elif data['operation'] == 'Change':
        action = PolicykitEditRole()
        action.role = CommunityRole.objects.filter(name=html.unescape(data['name']))[0]
    else:
        return HttpResponseBadRequest()

    action.community = user.constitution_community
    action.initiator = user
    action.name = data['role_name']
    action.description = data['description']
    action.save(evaluate_action=False)
    action.permissions.set(Permission.objects.filter(name__in=data['permissions']))
    action.save(evaluate_action=True)

    return HttpResponse()

@login_required
def role_action_users(request):
    from constitution.models import (PolicykitAddUserRole,
                                     PolicykitRemoveUserRole)

    from policyengine.models import CommunityRole, CommunityUser

    data = json.loads(request.body)
    user = get_user(request)

    action = None
    if data['operation'] == 'Add':
        action = PolicykitAddUserRole()
    elif data['operation'] == 'Remove':
        action = PolicykitRemoveUserRole()
    else:
        return HttpResponseBadRequest()

    action.community = user.constitution_community
    action.initiator = user
    action.role = CommunityRole.objects.filter(name=data['role'])[0]
    action.save(evaluate_action=False)
    action.users.set(CommunityUser.objects.filter(username=data['user']))
    action.save(evaluate_action=True)

    return HttpResponse()

@login_required
def role_action_remove(request):
    from constitution.models import PolicykitDeleteRole

    from policyengine.models import CommunityRole

    data = json.loads(request.body)
    user = get_user(request)

    action = PolicykitDeleteRole()
    action.community = user.constitution_community
    action.initiator = user
    try:
        action.role = CommunityRole.objects.get(pk=data['role'], community=user.community.community)
    except CommunityRole.DoesNotExist:
        raise Http404("Role does not exist")
    action.save()

    return HttpResponse()

@login_required
def document_action_save(request):
    from constitution.models import (PolicykitAddCommunityDoc,
                                     PolicykitChangeCommunityDoc)

    from policyengine.models import CommunityDoc

    data = json.loads(request.body)
    user = get_user(request)

    action = None
    if data['operation'] == 'Add':
        action = PolicykitAddCommunityDoc()
    elif data['operation'] == 'Change':
        action = PolicykitChangeCommunityDoc()
        try:
            action.doc = CommunityDoc.objects.get(id=data['doc'], community=user.community.community)
        except CommunityDoc.DoesNotExist:
            raise Http404("Document does not exist")
    else:
        return HttpResponseBadRequest()

    action.community = user.constitution_community
    action.initiator = user
    action.name = data['name']
    action.text = data['text']
    action.save()

    return HttpResponse()

@login_required
def document_action_remove(request):
    from constitution.models import PolicykitDeleteCommunityDoc

    from policyengine.models import CommunityDoc

    data = json.loads(request.body)
    user = get_user(request)

    action = PolicykitDeleteCommunityDoc()
    action.community = user.constitution_community
    action.initiator = user
    try:
        action.doc = CommunityDoc.objects.get(id=data['doc'], community=user.community.community)
    except CommunityDoc.DoesNotExist:
        raise Http404("Document does not exist")
    action.save()

    return HttpResponse()

@login_required
def document_action_recover(request):
    from constitution.models import PolicykitRecoverCommunityDoc

    from policyengine.models import CommunityDoc

    data = json.loads(request.body)
    user = get_user(request)

    action = PolicykitRecoverCommunityDoc()
    action.community = user.constitution_community
    action.initiator = user
    try:
        action.doc = CommunityDoc.objects.get(id=data['doc'], community=user.community.community)
    except CommunityDoc.DoesNotExist:
        raise Http404("Document does not exist")
    action.save()

    return HttpResponse()
