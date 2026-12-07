import logging

logger = logging.getLogger(__name__)


def get_slack_user_fields(user_info):
    """
    Get SlackUser fields from Slack 'user' type

    https://api.slack.com/types/user
    """
    return {
        "username": user_info["id"],
        "readable_name": user_info["profile"]["real_name"],
        "avatar": user_info["profile"]["image_24"],
    }


def get_admin_user_token(community):
    """Get admin token for a user that installed PolicyKit to this Slack org"""
    from integrations.slack.models import SlackUser

    admin_users = SlackUser.objects.filter(community=community, is_community_admin=True, access_token__isnull=False)
    if admin_users.first() is not None:
        return admin_users.first().access_token
    return None
