from django.urls import path

from . import views

app_name = "sourcing"
urlpatterns = [
    path("", views.index, name="index"),
    path("case/<int:case_id>/", views.index, name="case"),
    path("case/<int:case_id>/new/", views.compose, name="new"),
    path("rfq/<int:pk>/revise/", views.compose, name="revise"),
    path("rfq/<int:pk>/", views.detail, name="detail"),
    path("invitation/<int:pk>/", views.respond, name="respond"),
]
