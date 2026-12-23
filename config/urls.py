from django.urls import include, path, register_converter

from core import views
from sitepages import urls as public


class Language:
    regex = "en|fr"

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


register_converter(Language, "locale")
urlpatterns = [
    path("", views.landing),
    path("healthz/", views.health),
    *getattr(public, "global_patterns", []),
    path("<locale:lang>/portal/", views.portal, name="portal"),
    path("<locale:lang>/files/<uuid:key>/download/", views.download, name="download"),
    path("<locale:lang>/accounts/", include("accounts.urls")),
    path("<locale:lang>/cases/", include("cases.urls")),
    path("<locale:lang>/relations/", include("suppliers.urls")),
    path("<locale:lang>/operations/", include("operations.urls")),
    path("<locale:lang>/sourcing/", include("sourcing.urls")),
    path("<locale:lang>/", include("sitepages.urls")),
]
handler400 = handler403 = handler404 = handler500 = views.error
