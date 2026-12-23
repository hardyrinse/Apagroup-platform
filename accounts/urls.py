from django.urls import path

from . import access, views

urlpatterns = [
    path("organization/", views.organization_profile, name="organization_profile"),
    path("access/", access.access, name="access"),
    path("access/invite/", access.invite, name="invite"),
    path("access/<int:pk>/", access.manage, name="manage"),
    path("login/", views.sign_in, name="login"),
    path("logout/", views.sign_out, name="logout"),
    path("register/", views.request_link, {"register": True}, name="register"),
    path("reset/", views.request_link, name="reset"),
    path("confirm/<uuid:nonce>/", views.confirm, name="confirm"),
    path("settings/", views.settings, name="settings"),
    path("switch/", views.switch, name="switch"),
    path("password/", views.change_password, name="password"),
]
