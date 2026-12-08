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
        "policy_name": run.policy_name,
        "installed_policy_id": run.installed_policy_id,
        "community_name": run.community_context.get("name"),
    }


def validate_request(data):
    if not isinstance(data, dict) or set(data) - {
        "mode",
        "policy_text",
        "script",
        "scenarios",
        "policy_name",
        "policy_kind",
        "authoring",
        "configuration",
    }:
        raise ValidationError(
            "Only policy text, mode, script, and scenarios may be submitted"
        )
    configuration = data.get("configuration", {})
    if not isinstance(configuration, dict) or len(json.dumps(configuration, allow_nan=False)) > 50000:
        raise ValidationError("Configuration must be a JSON object of at most 50,000 characters")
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
    if data.get("policy_kind", "platform") != "platform":
        raise ValidationError(
            "This generation and test workflow currently installs Slack platform policies"
        )
    name = data.get("policy_name", text.strip().split("\n")[0][:100])
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValidationError("Enter a policy name of 1–100 characters")
    authoring = data.get("authoring")
    if authoring is not None:
        from coding_agent.authoring.schema import validate_state

        authoring = validate_state(authoring)
    if mode == "supplied":
        from coding_agent.contract import validate_scenarios

        try:
            validate_scenarios(scenarios)
        except (ValueError, TypeError) as exc:
            raise ValidationError(str(exc)) from exc
    return {
        "configuration": configuration,
        "policy_name": name.strip(),
        "policy_kind": "platform",
        "authoring_state": authoring,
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


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def diagnostics(request):
    """What the engine recorded about this community's policies running.

    The point of this endpoint is that an agent which wrote a policy can read
    back why it did not work -- the traceback through its own lines, or the
    one filter condition the event missed -- instead of being told to "review
    setup(ctx)". Scoped to the caller's community, like every other view here.
    """
    from policyengine import diagnostics as records
    from policyengine.models import Policy

    community = get_user(request).community.community
    policy = None
    if request.query_params.get("policy"):
        policy = get_object_or_404(
            Policy, pk=request.query_params["policy"], community=community
        )
    try:
        limit = min(200, max(1, int(request.query_params.get("limit", 50))))
    except (TypeError, ValueError):
        raise ValidationError("limit must be a number")
    status = request.query_params.get("status") or None
    if status and status not in ("ok", "error", "skipped"):
        raise ValidationError("status is one of ok, error, skipped")
    phase = request.query_params.get("phase") or None
    if phase and phase not in ("event", "callback", "install", "match"):
        raise ValidationError("phase is one of event, callback, install, match")
    since = None
    if request.query_params.get("since"):
        from django.utils import timezone as tz
        from django.utils.dateparse import parse_datetime

        since = parse_datetime(request.query_params["since"])
        if since is None:
            raise ValidationError("since must be an ISO-8601 timestamp")
        if tz.is_naive(since):
            since = tz.make_aware(since)
    return Response(
        records.report(
            policy=policy,
            community=None if policy else community,
            status=status,
            phase=phase,
            since=since,
            oldest_first=request.query_params.get("oldest_first") in ("1", "true"),
            limit=limit,
        )
    )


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
    from coding_agent.context import for_community

    try:
        payload["community_context"] = for_community(community)
    except Exception as exc:
        raise AgentUnavailable(
            "Could not load the connected Slack channels. Check the integration and retry."
        ) from exc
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


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def install(request, run_id):
    """Explicitly install the immutable artifact from a passing run, once."""
    from django.utils import timezone
    from coding_agent.contract import RUNTIME, fingerprint, script_hash
    from coding_agent.context import for_community
    from policyengine.models import Policy
    from policyengine.script_runtime import install_script_policy, PolicyScriptError
    from webapi.models import PolicyAuthoringState

    user = get_user(request)
    if not user.is_community_admin:
        raise PermissionDenied("Community administrator access is required")
    if (
        not isinstance(request.data, dict)
        or set(request.data) - {"confirm"}
        or request.data.get("confirm") is not True
    ):
        raise ValidationError(
            "Confirm installation of the tested script in this community"
        )
    run = get_object_or_404(
        AgentRun.objects.select_for_update(),
        pk=run_id,
        community=user.community.community,
    )
    if run.installed_at:
        if not run.installed_policy_id:
            raise ValidationError(
                "This run was already installed and its policy was subsequently deleted"
            )
        return Response(
            {
                "success": True,
                "policy_id": run.installed_policy_id,
                "already_installed": True,
            }
        )
    result = run.result
    script = result.get("script", "")
    report = result.get("stages", {}).get("report", {}).get("output", {})
    if (
        run.status != "completed"
        or result.get("runtime") != RUNTIME
        or not report.get("all_passed")
        or not report.get("scenarios")
        or not script
    ):
        raise ValidationError(
            "Only a script with passing PolicyKit runtime scenarios can be installed"
        )
    if result.get("configuration", {}) != run.configuration:
        raise ValidationError("Configuration changed after testing; run the scenarios again")
    if result.get("runtime_fingerprint") != fingerprint() or result.get(
        "script_hash"
    ) != script_hash(script):
        raise ValidationError(
            "The runtime or script changed after testing. Run the scenarios again before installing"
        )
    try:
        context = for_community(run.community)
    except Exception as exc:
        raise AgentUnavailable(
            "Could not read the Slack integration. Nothing was installed"
        ) from exc
    if context["team_id"] != run.community_context.get("team_id"):
        raise ValidationError(
            "The connected workspace changed. Generate and test again for this workspace"
        )
    from webapi.demo import LocalDemoAdapter
    from integrations.slack.runtime import SlackPlatformAdapter
    from coding_agent.installation import InstallationAdapter
    from policyengine.capabilities import requested_capabilities

    policy = None
    try:
        with transaction.atomic():
            policy = Policy.objects.create(
                community=run.community,
                kind=run.policy_kind,
                name=run.policy_name,
                description=run.policy_text,
                script_code=script,
                configuration=run.configuration,
                capabilities=requested_capabilities(script),
                is_active=True,
            )
            adapter = (
                LocalDemoAdapter()
                if context["demo"]
                else SlackPlatformAdapter(run.community)
            )
            registry = install_script_policy(
                policy, platform=InstallationAdapter(adapter)
            )
            if run.authoring_state is not None:
                PolicyAuthoringState.objects.create(
                    policy=policy, data=run.authoring_state
                )
            run.installed_policy = policy
            run.installed_at = timezone.now()
            run.save(update_fields=["installed_policy", "installed_at", "updated_at"])
    except Exception as exc:
        # install_script_policy records the failure before re-raising. Read it
        # while the savepoint data is still visible: this whole view is one
        # transaction, so the row goes away with the rolled-back policy, but
        # the dict handed to the agent does not.
        from policyengine import diagnostics as records
        from policyengine.models import PolicyDiagnostic

        recorded = (
            PolicyDiagnostic.objects.filter(
                policy=policy, phase=PolicyDiagnostic.INSTALL
            )
            .order_by("-created_at")
            .first()
            if policy and policy.pk
            else None
        )
        raise ValidationError(
            {
                "detail": "The script could not be installed. No active policy was saved.",
                "error": records.describe(exc),
                "diagnostic": records.as_dict(recorded) if recorded else None,
            }
        ) from exc
    return Response(
        {
            "success": True,
            "policy_id": policy.pk,
            "community_name": context["name"],
            "handlers": registry,
            "action_types": list(registry),
        },
        status=201,
    )
