from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.models import Organization
from core.i18n import tr
from core.models import Document
from operations.services import audit, notify
from sitepages.models import Interest

from .forms import (
    DecisionForm,
    DirectoryForm,
    EvidenceForm,
    FollowUpForm,
    OutcomeForm,
    ProfileForm,
)
from .models import Evidence, SupplierProfile, evidence_labels
from .permissions import directory, is_verifier, reviewer_active
from .services import check_evidence, record, submit


def conflict(request):
    return render(request, "suppliers/conflict.html", status=409)


def dossier(request, profile):
    if not profile:
        return {}
    batches = profile.evidence.all()
    if is_verifier(request.membership):
        # Only submitted batches can be considered by a reviewer.
        batches = batches.filter(review__status="submitted")
    evidence = Paginator(batches, 10).get_page(request.GET.get("batch"))
    labels = evidence_labels()
    lookup = {str(item.pk): item for item in evidence}
    for item in evidence:
        item.documents = []
    for doc in Document.objects.filter(
        content_type=ContentType.objects.get_for_model(Evidence),
        object_id__in=lookup.keys(),
    ).defer("data"):
        lookup[doc.object_id].documents.append((labels.get(doc.classification), doc))
    return {"history": profile.history.select_related("actor"), "evidence": evidence}


@require_http_methods(["GET", "POST"])
@transaction.atomic
def index(request):
    member = request.membership
    if member is None:
        return redirect(f"/{request.lang}/accounts/login/?next={request.path}")
    if member.role == "supplier" and member.organization.kind == "supplier":
        return portal(request, member)
    if (
        member.organization.kind != "staff"
        or member.role not in ("officer", "verifier")
        or request.method != "GET"
    ):
        raise PermissionDenied
    form = DirectoryForm(request.lang, request.GET)
    verifier = is_verifier(member)
    if not verifier:
        del form.fields["status"]
    queryset = (
        directory(member)
        .select_related("organization", "registration_country")
        .prefetch_related("countries", "capabilities", "manufacturing_countries")
    )
    results = form.filtered(queryset).order_by("-updated_at", "-pk")
    page = Paginator(results, 20).get_page(request.GET.get("page"))
    if verifier:
        for item in page:
            item.accessible = item.reviewer_grant_id == member.pk or not item.assigned
    return render(
        request, "suppliers/directory.html", {"form": form, "page": page, "verifier": verifier}
    )


def portal(request, member):
    organization = member.organization
    profiles = SupplierProfile.objects
    if request.method == "POST":
        # Serialize concurrent first saves before a profile row exists.
        Organization.objects.select_for_update().get(pk=organization.pk)
        profiles = profiles.select_for_update()
    profile = profiles.filter(organization=organization).first()
    version = profile.version if profile else 0
    action = None
    if request.method == "POST":
        if request.POST.get("version") != str(version):
            return conflict(request)
        action = request.POST.get("action")
        if action not in ("save", "submit", "revise"):
            raise PermissionDenied

    editable = not profile or profile.can_edit
    form = (
        ProfileForm(
            request.lang,
            request.POST if action == "save" else None,
            instance=profile,
            initial=None if profile else {"email": request.user.email},
        )
        if editable
        else None
    )
    evidence_form = EvidenceForm(
        request.POST if action == "submit" else None, request.FILES if action == "submit" else None
    )
    if action == "save":
        if not editable:
            raise PermissionDenied
        if form.is_valid():
            profile = form.save(commit=False)
            profile.organization = organization
            profile.version += 1
            profile.save()
            form.save_m2m()
            audit(request.user, "supplier_profile_saved", profile)
            messages.success(
                request,
                tr(
                    "Profile saved. Submit evidence for review.",
                    "Profil enregistré. Envoyez votre justificatif pour examen.",
                ),
            )
            return redirect("supplier_index", lang=request.lang)
    elif action == "submit":
        if not profile or not editable:
            raise PermissionDenied
        if evidence_form.is_valid():
            try:
                with transaction.atomic():
                    sent = submit(profile, request.user, evidence_form.cleaned_data)
            except ValidationError as exc:
                evidence_form.add_error(None, exc)
            else:
                if sent:
                    messages.success(
                        request,
                        tr("Evidence submitted for review.", "Justificatif transmis pour examen."),
                    )
                else:
                    messages.warning(
                        request,
                        tr(
                            "File quarantined. Review has not started. Submit a cleared version.",
                            "Fichier en quarantaine. L’examen n’a pas commencé. Déposez une version validée.",
                        ),
                    )
                return redirect("supplier_index", lang=request.lang)
    elif action == "revise":
        if not profile or profile.status != "verified" or not request.POST.get("confirm"):
            raise PermissionDenied
        profile.reviewer = None
        profile.reviewer_grant = None
        record(profile, request.user, "registered")
        return redirect("supplier_index", lang=request.lang)

    interests = (
        Interest.objects.filter(organization=organization)
        .select_related("page")
        .order_by("-created_at")
    )
    for interest in interests:
        if interest.page.active:
            interest.title = interest.page.label(request.lang)
            interest.link = interest.page.url(request.lang)
    return render(
        request,
        "suppliers/portal.html",
        {
            "editing": editable and (not profile or request.GET.get("edit") or action == "save"),
            "profile": profile,
            "version": version,
            "form": form,
            "evidence_form": evidence_form,
            "interests": interests,
            **dossier(request, profile),
        },
        status=400 if action else 200,
    )


@require_http_methods(["GET", "POST"])
@transaction.atomic
def detail(request, pk):
    member = request.membership
    if not member or not is_verifier(member):
        raise PermissionDenied
    records = directory(member)
    if request.method == "POST":
        records = records.select_for_update()
    profile = get_object_or_404(records, pk=pk)
    assigned = profile.reviewer_id == member.user_id and profile.reviewer_grant_id == member.pk
    available = (
        not assigned
        and profile.status in ("submitted", "reviewing", "verified", "rejected", "suspended")
        and not reviewer_active(profile)
    )
    if not assigned and not available:
        raise PermissionDenied

    action = None
    if request.method == "POST":
        if request.POST.get("version") != str(profile.version):
            return conflict(request)
        action = request.POST.get("action")
        if action == "claim" and available:
            evidence = check_evidence(profile)
            profile.reviewer = request.user
            profile.reviewer_grant = member
            if profile.status == "submitted":
                record(profile, request.user, "reviewing", evidence)
            else:
                profile.version += 1
                profile.save()
            audit(request.user, "supplier_assigned", profile)
            return redirect("supplier_detail", lang=request.lang, pk=pk)
        if not assigned or action not in ("decide", "followup", "complete"):
            raise PermissionDenied

    if not assigned:
        # Claim is explicit. No contacts, evidence, reviews or notes before assignment.
        return render(request, "suppliers/claim.html", {"profile": profile})

    decision = (
        DecisionForm(profile.status, request.POST if action == "decide" else None)
        if profile.status in ("reviewing", "verified")
        else None
    )
    followup = FollowUpForm(request.POST if action == "followup" else None)
    outcome = OutcomeForm(request.POST if action == "complete" else None, auto_id=False)
    task = None
    if action == "decide":
        if not decision:
            raise PermissionDenied
        if decision.is_valid():
            data = decision.cleaned_data
            record(profile, request.user, data["decision"], check_evidence(profile), data["reason"])
            return redirect("supplier_detail", lang=request.lang, pk=pk)
    elif action == "followup" and followup.is_valid():
        task = followup.save(commit=False)
        task.action = followup.cleaned_data["task_action"]
        task.owner = request.user
        task.profile = profile
        task.save()
        audit(request.user, "supplier_followup", task)
        notify(
            request.user,
            "followup_created",
            task,
            "Supplier follow-up scheduled.",
            "Suivi fournisseur planifié.",
        )
        return redirect("supplier_detail", lang=request.lang, pk=pk)
    elif action == "complete":
        task_id = request.POST.get("task", "")
        if not task_id.isdecimal() or len(task_id) > 18:
            raise PermissionDenied
        task = get_object_or_404(profile.followups, pk=task_id, owner=request.user, outcome="")
        if outcome.is_valid():
            task.outcome = outcome.cleaned_data["outcome"]
            task.completed_at = timezone.now()
            task.save()
            audit(request.user, "supplier_followup_completed", task)
            return redirect("supplier_detail", lang=request.lang, pk=pk)
    return render(
        request,
        "suppliers/detail.html",
        {
            "profile": profile,
            "decision": decision,
            "followup": followup,
            "outcome": outcome,
            "followups": profile.followups.select_related("owner"),
            "task": task,
            "today": timezone.localdate(),
            **dossier(request, profile),
        },
        status=400 if action else 200,
    )
