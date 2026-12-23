from django.urls import include, path

from . import publishing, views

global_patterns = [
    path("robots.txt", views.robots),
    path("sitemap-<str:locale>.xml", views.sitemap),
]
urlpatterns = [
    path("business/", include("sitepages.business")),
    path("site-editor/", publishing.catalogue, name="catalogue"),
    path("site-editor/new/<slug:kind>/", publishing.edit, name="edition_new"),
    path("site-editor/edit/<slug:target>/<slug:code>/", publishing.edit, name="edition_edit"),
    path("site-editor/revise/<int:pk>/", publishing.edit, name="edition_revise"),
    path("site-editor/revision/<int:pk>/", publishing.edition, name="edition"),
    path(
        "site-editor/preview/<uuid:key>/",
        publishing.illustration,
        {"private": True},
        name="image_preview",
    ),
    path("illustrations/<uuid:key>/", publishing.illustration, name="image_public"),
    path("", views.public),
    path("<slug:segment>/", views.public),
    path("<slug:segment>/<slug:slug>/", views.public),
]
