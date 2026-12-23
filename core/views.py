from hashlib import sha256
from importlib import import_module

from django.db import connection
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_GET

from .i18n import tr
from .models import Document
from .overview import metrics, recent


def landing(request):
    preferred = getattr(getattr(request.user, "preference", None), "locale", request.lang)
    return redirect("/" + request.session.get("language", preferred) + "/")


def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return JsonResponse({"status": "ok"})


@require_GET
def portal(request):
    m = request.membership
    if not m:
        return redirect(f"/{request.lang}/accounts/login/")
    links = [
        (
            ("client",),
            "accounts/organization",
            tr("Organization profile", "Profil de l’organisation"),
        ),
        (
            ("client", "officer", "evaluator", "approver"),
            "cases",
            tr("Requests & assignments", "Demandes et missions"),
        ),
        (("client",), "cases/new", tr("Start a request", "Créer une demande")),
        (
            ("supplier", "officer", "verifier"),
            "relations",
            tr("Supplier records", "Dossiers fournisseurs"),
        ),
        (
            ("supplier", "officer", "evaluator", "approver"),
            "sourcing",
            tr("Consultations & quotations", "Consultations et offres"),
        ),
        (("editor",), "site-editor", tr("Publishing", "Publication")),
        (("business",), "business", tr("Business development", "Développement commercial")),
        (("admin",), "accounts/access", tr("Accounts & roles", "Comptes et rôles")),
        (("admin",), "cases/workflows", tr("Workflows", "Processus")),
        (("admin",), "operations/system", tr("System settings", "Paramètres système")),
        (("auditor",), "operations/audit", tr("Activity log", "Journal d’activité")),
        (("analyst",), "operations/reports", tr("Analytics & exports", "Analyses et exports")),
    ]
    return render(
        request,
        "portal.html",
        {
            "metrics": metrics(m),
            "recent": recent(m),
            "links": [(p, t) for roles, p, t in links if m.role in roles],
        },
    )


@require_GET
def download(request, key):
    from operations.services import audit

    if not request.membership:
        raise Http404
    doc = get_object_or_404(
        Document.objects.defer("data").select_related("content_type"), key=key, status="cleared"
    )
    app = doc.content_type.app_label
    if app not in {"cases", "suppliers", "sourcing"} or not doc.parent:
        raise Http404
    permissions = import_module(app + ".permissions")
    if not permissions.can_download(request.membership, doc.parent, doc):
        raise Http404
    payload = bytes(doc.data)
    if sha256(payload).hexdigest() != doc.digest:
        raise Http404
    audit(request.user, "file_download", doc)
    response = HttpResponse(payload, content_type="application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(True, doc.original_name)
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


def error(request, exception=None, status=None):
    from django.core.exceptions import PermissionDenied

    if status is None:
        status = (
            500
            if exception is None
            else 404
            if isinstance(exception, Http404)
            else 403
            if isinstance(exception, PermissionDenied)
            else 400
        )
    return render(request, "error.html", {"status": status}, status=status)


def csrf_failure(request, reason=""):
    return error(request, status=403)
