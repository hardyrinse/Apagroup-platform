from django.urls import path

from . import views

urlpatterns = [
    path("", views.listing, name="cases"),
    path("new/", views.new, name="case_new"),
    path("workflows/", views.workflows, name="workflows"),
    path("areas/", views.areas, name="areas"),
    path("<int:pk>/", views.detail, name="case_detail"),
]
