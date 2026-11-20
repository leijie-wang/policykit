# Create your tasks here
from __future__ import absolute_import, unicode_literals

from celery import shared_task
from policyengine.models import LogAPICall
from integrations.reddit.models import RedditCommunity, RedditUser, RedditMakePost
import datetime
import logging
import json

logger = logging.getLogger(__name__)


def is_policykit_action(community, name, call_type, test_a, test_b):
    recent = datetime.datetime.now() - datetime.timedelta(minutes=2)
    calls = LogAPICall.objects.filter(community=community, created_at__gte=recent, call_type=call_type)
    return any(json.loads(call.extra_info).get(test_b) == test_a for call in calls)

@shared_task
def reddit_listener_actions():
    for community in RedditCommunity.objects.all():
        actions = []

        res = community.make_call('r/policykit/about/unmoderated')

        call_type = 'api/submit'

        for item in res['data']['children']:
            data = item['data']

            if not is_policykit_action(community, data['name'], call_type, data['title'], 'title'):

                post_exists = RedditMakePost.objects.filter(name=data['name'])

                if not post_exists.exists():
                    logger.info('make new action')

                    new_api_action = RedditMakePost()
                    new_api_action.community = community
                    new_api_action.text = data['selftext']
                    new_api_action.title = data['title']
                    new_api_action.name = data['name']

                    u,_ = RedditUser.objects.get_or_create(username=data['author'],
                                                           community=community)
                    new_api_action.initiator = u
                    actions.append(new_api_action)


        for action in actions:
            action.community_origin = True
            action.save() # dispatch the observed platform event
