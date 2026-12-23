from django.utils.translation import get_language


def tr(en: str, fr: str) -> str:
    return fr if get_language() == "fr" else en
