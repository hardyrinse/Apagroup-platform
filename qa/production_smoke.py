"""Exercise the built assets and production routing with no external delivery."""

import os
import secrets

import django


def smoke():
    from django.templatetags.static import static
    from django.test import Client

    from sitepages.models import Taxon

    host = "release.example.invalid"
    client = Client(HTTP_HOST=host)
    assert client.get("/en/").status_code == 301
    assert client.get("/healthz/", secure=True).json() == {"status": "ok"}
    for lang in ("en", "fr"):
        page = client.get(f"/{lang}/", secure=True)
        assert page.status_code == 200
        assert f'lang="{lang}"'.encode() in page.content
        assert page["Strict-Transport-Security"].startswith("max-age=")
        assert client.get(Taxon.objects.get(pk="F04").url(lang), secure=True).status_code == 200
        assert client.get(f"/{lang}/portal/", secure=True).status_code == 302
    for name in ("apa.js", "apa.css", "mark.svg", "port.svg", "sectors.svg"):
        url = static(name)
        assert url != "/static/" + name
        response = client.get(url, secure=True)
        assert response.status_code == 200 and int(response["Content-Length"]) > 0
        response.close()
    print("Production smoke passed for both languages and hashed assets")


if __name__ == "__main__":
    if not os.getenv("PGDATABASE"):
        raise SystemExit("Use a migrated disposable PostgreSQL database")
    os.environ.update(
        APA_ENV="production",
        SITE_URL="https://release.example.invalid",
        SECRET_KEY=secrets.token_urlsafe(64),
        EMAIL_HOST="smtp.example.invalid",
        EMAIL_HOST_USER="test",
        EMAIL_HOST_PASSWORD=secrets.token_hex(24),
        DEFAULT_FROM_EMAIL="test@example.invalid",
        DJANGO_SETTINGS_MODULE="config.settings",
    )
    django.setup()
    smoke()
