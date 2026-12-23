from datetime import datetime
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from accounts.models import Membership
from core.files import scanner_configured
from core.i18n import tr
from core.models import Document

from .models import AuditEvent, DailySummary, Delivery, Policy
from .reports import Filters, export, project, report
from .services import audit, current, replay


def role(required=None):
    def wrap(view):
        @wraps(view)
        def guarded(request, *args, **kwargs):
            member = request.membership
            if not member or (required and member.role != required):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return guarded

    return wrap


@role()
@require_http_methods(["GET", "POST"])
def inbox(request):
    jobs = (
        Delivery.objects.filter(
            membership=request.membership, role=request.membership.role, channel="app", state="sent"
        )
        .select_related("membership__user", "membership__organization")
        .order_by("-sent_at", "-pk")
    )
    if request.method == "POST":
        pk = request.POST.get("read", "")
        if not pk.isdecimal() or len(pk) > 18:
            raise Http404
        job = get_object_or_404(jobs, pk=pk)
        if not current(job):
            raise Http404
        job.read = True
        job.save(update_fields=["read"])
        return redirect(request.path)
    page = Paginator(jobs, 20).get_page(request.GET.get("page"))
    entries = []
    for job in page:
        if current(job):
            route = {
                "cases.case": f"cases/{job.object_id}",
                "sourcing.rfq": f"sourcing/rfq/{job.object_id}",
                "sourcing.invitation": f"sourcing/invitation/{job.object_id}",
                "suppliers.supplierprofile": f"relations/{job.object_id}"
                if job.role == "verifier"
                else "relations",
                "suppliers.followup": "relations",
                "sitepages.inquiry": f"business/{job.object_id}",
            }.get(
                job.resource, "operations/reports" if job.event.startswith("summary:") else "portal"
            )
            entries.append((job, tr(job.en, job.fr), route))
    return render(request, "operations/inbox.html", {"page": page, "entries": entries})


@role("auditor")
@require_GET
def history(request):
    events = AuditEvent.objects.only("at", "action", "actor_id", "resource")
    action = request.GET.get("action", "")[:120]
    if action:
        events = events.filter(action=action)
    page = Paginator(events, 40).get_page(request.GET.get("page"))
    return render(request, "operations/audit.html", {"page": page, "action": action})


class Controls(forms.ModelForm):
    class Meta:
        model = Policy
        fields = ("version", "mail", "daily_summary", "lead_hours", "reminder_en", "reminder_fr")
        widgets = {"version": forms.HiddenInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mail"].label = tr(
            "Send operational email", "Envoyer les courriels opérationnels"
        )
        self.fields["daily_summary"].label = tr(
            "Daily report and reminder to analysts", "Rapport quotidien et rappel aux analystes"
        )
        self.fields["lead_hours"] = forms.IntegerField(
            label=tr(
                "Remind suppliers before closing (hours)",
                "Prévenir les fournisseurs avant la clôture (heures)",
            ),
            min_value=1,
            max_value=720,
        )
        self.fields["reminder_en"].label = tr("Reminder in English", "Rappel en anglais")
        self.fields["reminder_fr"].label = tr("Reminder in French", "Rappel en français")

    def clean(self):
        data = super().clean()
        if data.get("version") != self.instance.version:
            raise forms.ValidationError(
                tr("Settings changed. Reload this page.", "Paramètres modifiés. Rechargez la page.")
            )
        return data


def backup_time():
    try:
        value = (settings.LOCAL_DIR / "last-backup.txt").read_text().strip()
        return datetime.fromisoformat(value)
    except (OSError, ValueError):
        return None


@role("admin")
@require_http_methods(["GET", "POST"])
@transaction.atomic
def system(request):
    policy, _ = Policy.objects.select_for_update().get_or_create(pk=1)
    if request.method == "POST" and "rescan" in request.POST:
        if not scanner_configured() or policy.scan_requested_by_id:
            raise Http404
        end = (
            Document.objects.filter(status="quarantined")
            .order_by("-pk")
            .values_list("pk", flat=True)
            .first()
        )
        if not end:
            raise Http404
        policy.scan_requested_by = request.membership
        policy.scan_through = end
        policy.scan_cursor = 0
        policy.save(update_fields=["scan_requested_by", "scan_cursor", "scan_through"])
        audit(request.user, "rescan_requested", policy)
        messages.success(request, tr("Repeat scan queued.", "Nouvelle analyse mise en attente."))
        return redirect(request.path)
    if request.method == "POST" and "replay" in request.POST:
        pk = request.POST["replay"]
        if not pk.isdecimal() or len(pk) > 18 or not replay(request.user, pk):
            raise Http404
        messages.success(request, tr("Job queued again.", "Tâche remise en attente."))
        return redirect(request.path)
    form = Controls(request.POST if request.method == "POST" else None, instance=policy)
    if form.is_valid():
        policy.version += 1
        form.save()
        audit(request.user, "policy_changed", policy, str(policy.version))
        messages.success(
            request, tr("Notification policy saved.", "Règles de notification enregistrées.")
        )
        return redirect(request.path)
    failed = (
        Delivery.objects.filter(state="failed")
        .only("due", "attempts", "channel")
        .order_by("due", "pk")
    )
    page = Paginator(failed, 20).get_page(request.GET.get("page"))
    access = Membership.objects.filter(
        Q(organization=request.membership.organization)
        | Q(organization__kind__in=["client", "supplier"])
    ).aggregate(
        users=Count("user", distinct=True),
        clients=Count("organization", filter=Q(organization__kind="client"), distinct=True),
        suppliers=Count("organization", filter=Q(organization__kind="supplier"), distinct=True),
    )
    return render(
        request,
        "operations/system.html",
        {
            "form": form,
            "page": page,
            "pending": Delivery.objects.filter(state="pending").count(),
            "quarantine": Document.objects.filter(status="quarantined").count(),
            "adapter": settings.EMAIL_BACKEND.split(".")[-2],
            "access": access,
            "scanner": bool(scanner_configured()),
            "scanning": bool(policy.scan_requested_by_id),
            "latest": Delivery.objects.filter(state="sent")
            .order_by("-sent_at")
            .values_list("sent_at", flat=True)
            .first(),
            "backup": backup_time(),
        },
    )


@role("analyst")
@require_GET
def reports(request):
    form = Filters(request.GET)
    if not form.is_valid():
        return render(request, "operations/reports.html", {"form": form}, status=400)
    result = report(request.membership, form.cleaned_data, request.lang)
    if request.GET.get("format") == "csv":
        return export(request, form, result)
    page = Paginator(result["cases"], 25).get_page(request.GET.get("page"))
    return render(
        request,
        "operations/reports.html",
        {
            **result,
            "page": page,
            "rows": [project(case) for case in page],
            "daily": DailySummary.objects.filter(team=request.membership.organization)[:7],
            "form": form,
        },
    )
