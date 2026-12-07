from django.urls import path
from . import views
from .authoring import views as authoring

urlpatterns = [
    path("authoring/context", authoring.context),
    path("authoring/chat", authoring.chat),
    path("authoring/flow", authoring.flow),
    path("authoring/resolve-field", authoring.resolve_field),
    path("authoring/generate", authoring.generate),
    path("health", views.health),
    path("diagnostics", views.diagnostics),
    path("examples", views.examples),
    path("runs", views.runs),
    path("runs/<uuid:run_id>", views.detail),
    path("runs/<uuid:run_id>/install", views.install),
]
