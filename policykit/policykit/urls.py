from django.conf import settings
from django.conf.urls import include, url
from django.contrib import admin
from django.urls import path, re_path
from webapi import views as webviews
from django.views.decorators.csrf import csrf_exempt
from policyengine import views as policyviews, api_views as policyapiviews
from policyengine.metagov_app import metagov_handler

# from schema_graph.views import Schema


def plugin_auth_callback(request, plugin_name):
    return metagov_handler.handle_oauth_callback(request, plugin_name)

@csrf_exempt
def handle_incoming_webhook(request, plugin_name, community_slug=None, community_platform_id=None):
    return metagov_handler.handle_incoming_webhook(
        request, plugin_name, community_slug=community_slug, community_platform_id=community_platform_id
    )


urlpatterns = [
    path('api/app/', include('webapi.urls')),
    path('login/', webviews.frontend_redirect, {"path": "login"}),
    path('connect/', webviews.frontend_redirect, {"path": "connect"}),
    path('onboarding/', webviews.frontend_redirect, {"path": "onboarding"}),
    path('authorize_platform/', policyviews.authorize_platform),
    path('authenticate_user/', policyviews.authenticate_user),
    path('auth/<str:plugin_name>/callback', plugin_auth_callback),
    path('logout/', policyviews.logout, name="logout"),
    path('main/policyengine/', include('policyengine.urls')),
    re_path(r'^main/?(?P<path>.*)$', webviews.legacy_frontend),

    path('admin/', admin.site.urls),

    # custom enable/disable views for integrations that use OAuth
    path('slack/', include('integrations.slack.urls')),
    path('reddit/', include('integrations.reddit.urls')),
    path('discord/', include('integrations.discord.urls')),
    path('discourse/', include('integrations.discourse.urls')),
    path('github/', include('integrations.github.urls')),
    path('opencollective/', include('integrations.opencollective.urls')),

    # default enable/disable views
    path('<slug:integration>/enable_integration', policyviews.enable_integration),
    path('<slug:integration>/disable_integration', policyviews.disable_integration),

    path('', webviews.frontend_redirect),
    url('^activity/', include('actstream.urls')),
    # webhook receivers
    path('api/hooks/<slug:plugin_name>', handle_incoming_webhook),
    path('api/hooks/<slug:plugin_name>/<slug:community_slug>', handle_incoming_webhook),
    path('api/hooks/<slug:plugin_name>/<slug:community_slug>/<slug:community_platform_id>', handle_incoming_webhook),
    # path("schema/", Schema.as_view()),
    path('api/members', policyapiviews.members),
    path('api/dashboard', policyapiviews.dashboard),
    path('api/community_doc', policyapiviews.community_doc),
    path('api/logs', policyapiviews.logs),
    path('api/settings', policyapiviews.settings),
    path('api/generated_policies/deploy', policyapiviews.deploy_generated_policy),
    path('api/generated_policies/context', policyapiviews.generated_policy_context),
]

if settings.POLICYKIT_SERVE_STATIC:
    from django.views.static import serve

    urlpatterns.append(re_path(
        r'^backend-static/(?P<path>.*)$', serve,
        {'document_root': settings.STATIC_ROOT},
    ))

if settings.DEBUG_TOOLBAR:
    urlpatterns.append(path('__debug__/', include('debug_toolbar.urls')))


if settings.DJANGO_SILK:
    urlpatterns += [path('silk/', include('silk.urls', namespace='silk'))]
