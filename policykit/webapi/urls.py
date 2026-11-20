from django.urls import include, path
from . import views, community

urlpatterns = [
    path("roles", community.roles),
    path("actions", community.actions),
    path("actions/<slug:platform>/<slug:action_type>", community.propose_action),
    path("integrations", community.integrations),
    path("integrations/<slug:name>", community.integration),
    path("onboarding", community.onboarding),
    path("connection/<slug:platform>", community.connection_choices),
    path("session", views.session),
    path("session/demo", views.demo_login),
    path("session/logout", views.sign_out),
    path("policies", views.policies),
    path("policies/<int:policy_id>", views.policy_detail),
    path("policies/<int:policy_id>/lifecycle", views.policy_lifecycle),
    path("policies/<int:policy_id>/authority", views.policy_authority),
    path("demo/events", views.demo_event),
    path("agent/", include("coding_agent.urls")),
]
