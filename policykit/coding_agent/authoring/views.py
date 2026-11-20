"""Kevin's authoring conversation, behind PolicyKit session/CSRF boundaries."""
import json
import os
import re

from django.conf import settings
from django.contrib.auth import get_user
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .prompts import build_system_prompt, FLOW_SYSTEM_PROMPT, RESOLVE_FIELD_SYSTEM_PROMPT, POLICY_OBJECT_SYSTEM_PROMPT
from .schema import bounded, validate_choices, validate_form, validate_state, validate_fields, clean_flow


class AssistantUnavailable(APIException):
    status_code = 503
    default_detail = "The policy assistant is unavailable. Your draft is unchanged; you can keep editing it."


def authoring_model():
    return os.environ.get("POLICYKIT_AUTHORING_MODEL") or os.environ.get("POLICYKIT_AGENT_MODEL")


def provider_configured():
    # Native profiles or backend IAM credentials; never requested from a browser.
    return any(os.environ.get(k) for k in ('AWS_BEARER_TOKEN_BEDROCK', 'AWS_PROFILE', 'AWS_ACCESS_KEY_ID',
                                          'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI', 'AWS_WEB_IDENTITY_TOKEN_FILE'))


def community_context(user):
    from coding_agent.context import for_community
    try:
        return for_community(user.community.community)
    except Exception:
        return {"name":user.community.community.community_name,"platform":user.community.platform,
                "roles":list(user.community.community.get_roles().values_list("role_name",flat=True)),
                "channels":[], "description":"", "context_error":"Could not load Slack channels. Check Settings → Integrations."}



@api_view(["GET"])
@permission_classes([IsAuthenticated])
def context(request):
    community = community_context(get_user(request))
    return Response({"community": community,
                     "live_authoring": bool(settings.POLICYKIT_AGENT_LIVE_ENABLED and authoring_model() and provider_configured()),
                     "live_generation": bool(settings.POLICYKIT_AGENT_LIVE_ENABLED and provider_configured() and not community.get("context_error"))})


def call_model(messages, system, model=None):
    """Only backend environment credentials are used; never forward them elsewhere."""
    if not settings.POLICYKIT_AGENT_LIVE_ENABLED or not authoring_model() or not provider_configured():
        raise AssistantUnavailable("Live authoring is disabled. You can edit the draft or start from the supplied example.")
    model = model or authoring_model()
    region = os.environ.get("AWS_REGION", "us-east-1")
    try:
        if os.environ.get("AWS_BEARER_TOKEN_BEDROCK"):
            import requests
            from urllib.parse import quote
            if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-\d", region):
                raise ValueError("Invalid region")
            response = requests.post(
                f"https://bedrock-runtime.{region}.amazonaws.com/model/{quote(model, safe='')}/converse",
                headers={"Authorization": "Bearer " + os.environ["AWS_BEARER_TOKEN_BEDROCK"]},
                json={"system": [{"text": system}], "messages": messages,
                      "inferenceConfig": {"maxTokens": 12000}}, timeout=(5, 60),
            )
            response.raise_for_status()
            result = response.json()
        else:
            import boto3
            from botocore.config import Config
            client = boto3.client("bedrock-runtime", region_name=region,
                                  config=Config(connect_timeout=5, read_timeout=60, retries={"max_attempts": 0}))
            result = client.converse(modelId=model, messages=messages,
                                     system=[{"text": system}], inferenceConfig={"maxTokens": 12000})
        text = "\n".join(b.get("text", "") for b in result["output"]["message"]["content"])
        decoder = json.JSONDecoder()
        for index, char in enumerate(text):
            if char == "{":
                try:
                    value, _ = decoder.raw_decode(text[index:])
                    if isinstance(value, dict):
                        return value
                except ValueError:
                    continue
        raise ValueError("No structured response")
    except Exception as exc:
        # Provider response bodies may contain account details or submitted text.
        raise AssistantUnavailable() from exc


def request_state(request, extra=()):
    user = get_user(request)
    if not user.is_community_admin:
        raise PermissionDenied("Community administrator access is required")
    if not isinstance(request.data, dict) or set(request.data) - {"state", "message", *extra}:
        raise ValidationError("Only a draft and message may be submitted")
    state = validate_state(request.data.get("state", {}))
    community = community_context(user)
    supplied = state.get("original", {}).get("community_context", {})
    community["description"] = supplied.get("description", "")
    return state, community


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def chat(request):
    state, community = request_state(request)
    message = request.data.get("message", "")
    if not isinstance(message, str) or not message.strip() or len(message) > 10000:
        raise ValidationError("Enter a message of 1–10,000 characters")
    if len(state["messages"]) > 98:
        raise ValidationError("This conversation has reached 100 messages. Save your draft and continue editing its blocks.")
    messages = []
    for item in state.get("messages", [])[-30:]:
        if messages and messages[-1]["role"] == item["role"]:
            messages[-1]["content"][0]["text"] += "\n" + item["text"]
        else:
            messages.append({"role": item["role"], "content": [{"text": item["text"]}]})
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    prompt = message + "\n\nCurrent user-edited draft (source of truth):\n" + json.dumps(state["form"])
    if messages and messages[-1]["role"] == "user":
        messages[-1]["content"][0]["text"] += "\n" + prompt
    else:
        messages.append({"role": "user", "content": [{"text": prompt}]})
    result = call_model(messages, build_system_prompt(community))
    if not isinstance(result.get("reply"), str):
        raise AssistantUnavailable()
    try:
        bounded(result)
        validate_choices(result)
        if result.get("form") is not None:
            validate_form(result["form"])
    except ValidationError as exc:
        raise AssistantUnavailable() from exc
    return Response({key: result[key] for key in ("reply", "options", "matrix", "form", "show_matrix", "show_form", "visualization", "generate_ready") if key in result})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def flow(request):
    state, community = request_state(request)
    payload = {"form": state["form"], "community": community,
               "user_messages": state.get("original", {}).get("messageEdits", {})}
    result = call_model([{"role": "user", "content": [{"text": json.dumps(payload)}]}], FLOW_SYSTEM_PROMPT)
    try:
        return Response({"flow": clean_flow(result, state['form'])})
    except ValidationError as exc:
        raise AssistantUnavailable() from exc


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def resolve_field(request):
    state, community = request_state(request, ('block_id', 'field_name', 'input_text'))
    block = next((b for b in state['form']['blocks'] if b['id'] == request.data.get('block_id')), None)
    field = next((f for f in block['fields'] if f.get('name') == request.data.get('field_name')), None) if block else None
    text = request.data.get('input_text')
    if not field or not isinstance(text, str) or not text.strip() or len(text) > 10000:
        raise ValidationError('Choose an existing field and enter its value.')
    try:
        payload = {'block': block, 'field': field, 'input_text': text, 'community': community}
        result = call_model([{'role': 'user', 'content': [{'text': json.dumps(payload)}]}], RESOLVE_FIELD_SYSTEM_PROMPT)
        updated = result['field']
        updated['name'] = field['name']
        updated['resolved'] = True
        validate_fields([updated])
        extra = result.get('extra_block')
        if extra and block['type'] != 'setting':
            extra.update(type='setting', parentId=block['id'], relation=None)
            validate_form({'blocks': [{**block, 'parentId': None}, extra]})
        else:
            extra = None
        return Response({'outcome': result.get('outcome', 'restructure'), 'field': updated, 'extra_block': extra})
    except (AssistantUnavailable, ValidationError, KeyError, TypeError, AttributeError):
        updated = {k: v for k, v in field.items() if k != 'options'}
        updated.update(type='text', value=text, resolved=True)
        return Response({'outcome': 'restructure', 'field': updated, 'extra_block': None})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def generate(request):
    from .export import validate_policy_object, render_policy_text
    state, community = request_state(request, ('policy_name',))
    name = request.data.get('policy_name', '')
    if not isinstance(name, str):
        raise ValidationError('The policy name must be text.')
    name = name.strip()
    if not name or len(name) > 100:
        raise ValidationError('Enter a policy name of 1–100 characters.')
    fields = state['form']['fields'] + [f for b in state['form']['blocks'] for f in b['fields']]
    unresolved = [f.get('label', f.get('name', f.get('id'))) for f in fields
                  if not f.get('optional', False) and (f.get('resolved') is False or f.get('value') in (None, '', []))]
    if unresolved:
        return Response({'valid': False, 'validation_errors': ['Resolve these choices first: ' + ', '.join(unresolved)]})
    payload = {'form': {**state['form'], 'policy_name': name}, 'community': community,
               'known_unresolved_fields': [], 'user_messages': state.get('original', {}).get('messageEdits', {}),
               'recent_replies': [m['text'] for m in state['messages'] if m['role'] == 'assistant'][-6:]}
    result = call_model([{'role': 'user', 'content': [{'text': json.dumps(payload)}]}], POLICY_OBJECT_SYSTEM_PROMPT)
    try:
        bounded(result)
        errors, warnings = validate_policy_object(result)
        # Ambiguities must be resolved before handing a specification to the coding agent.
        if result.get('ambiguities'):
            errors.append('Resolve the remaining ambiguities in the policy before generating a script.')
        return Response({'valid': not errors, 'validation_errors': errors, 'warnings': warnings,
                         'policy_text': render_policy_text(result) if not errors else None})
    except (ValidationError, TypeError, KeyError, AttributeError) as exc:
        raise AssistantUnavailable() from exc
