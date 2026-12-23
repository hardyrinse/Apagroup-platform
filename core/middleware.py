import secrets

from django.utils import translation
from django.utils.cache import add_never_cache_headers


class LanguageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        lang = request.path.split("/")[1]
        if lang not in ("en", "fr"):
            lang = request.session.get("language") or translation.get_language_from_request(request)
        request.lang = request.LANGUAGE_CODE = lang
        request.trace = secrets.token_hex(12)
        with translation.override(lang):
            response = self.get_response(request)
        response.setdefault("Content-Language", lang)
        response["X-Request-ID"] = request.trace
        response["Referrer-Policy"] = "same-origin"
        response.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
        )
        add_never_cache_headers(response)
        if request.path.split("/")[2:3] in (
            [name]
            for name in (
                "portal",
                "accounts",
                "cases",
                "sourcing",
                "operations",
                "relations",
                "files",
                "site-editor",
                "business",
            )
        ):
            response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        if view_kwargs.pop("lang", None) and request.session.get("language") != request.lang:
            request.session["language"] = request.lang


def context(request):
    lang = getattr(request, "lang", "en")
    other = "fr" if lang == "en" else "en"
    return {
        "lang": lang,
        "membership": getattr(request, "membership", None),
        "alternate_url": "/" + other + request.get_full_path()[3:],
        "other_lang": other,
    }
