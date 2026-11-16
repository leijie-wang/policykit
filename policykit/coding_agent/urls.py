from django.urls import path
from . import views

urlpatterns = [
    path("health", views.health),
    path("examples", views.examples),
    path("runs", views.runs),
    path("runs/<uuid:run_id>", views.detail),
]
