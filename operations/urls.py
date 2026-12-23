from django.urls import path

from . import views

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("system/", views.system, name="system"),
    path("reports/", views.reports, name="reports"),
    path("audit/", views.history, name="audit"),
]
