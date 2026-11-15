import requests
from django.conf import settings
from rest_framework.exceptions import APIException


class AgentUnavailable(APIException):
    status_code = 503
    default_detail = "The coding agent is unavailable. Check that its backend service is running."


def call_agent(method, path, payload=None):
    try:
        response = requests.request(
            method, settings.POLICYKIT_AGENT_URL + path,
            headers={"X-Agent-Token": settings.POLICYKIT_AGENT_TOKEN},
            json=payload, timeout=(3, 10),
        )
    except requests.RequestException as exc:
        raise AgentUnavailable() from exc
    if response.status_code == 404:
        return {"status": "failed", "error": "The agent restarted before this run was saved. Please run it again."}
    if response.status_code >= 400:
        raise AgentUnavailable("The agent could not accept this request. Check its configuration and the supplied scenarios.")
    try:
        return response.json()
    except ValueError as exc:
        raise AgentUnavailable() from exc
