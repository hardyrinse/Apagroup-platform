from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from core.files import attach
from core.i18n import tr
from core.models import Document
from operations.services import audit

from . import forms, services
from .labels import STATES, label
from .models import Case, Workflow
from .permissions import visible_documents


def submitted_pk(raw):
    return int(raw) if raw and len(raw) <= 18 and raw.isdecimal() else None


def require(request, *roles):
    member = request.membership
    if not member or member.role not in roles:
        raise PermissionDenied
    return member


@require_http_methods(["GET", "POST"])
def listing(request):
    member = require(request, "client", *services.STAFF)
    queue = services.queue(member)
    if request.method == "POST":
        with transaction.atomic():
            case = get_object_or_404(
                queue.select_for_update(),
                pk=submitted_pk(request.POST.get("claim")),
            )
            case.staff = member.organization
            case.officer = member.user
            case.version += 1
            case.save()
            audit(member.user, "case_claim", case)
        return redirect(case)
    cases = services.visible_cases(member).select_related("category").order_by("-updated_at", "-pk")
    status = request.GET.get("status")
    if status in STATES:
        cases = cases.filter(status=status)
    return render(
        request,
        "cases/list.html",
        {
            "states": [
                (key, label(pair))
                for key, pair in STATES.items()
                if key != "draft" or member.role == "client"
            ],
            "page": Paginator(cases, 20).get_page(request.GET.get("page")),
            "today": timezone.localdate(),
            "queue": queue.order_by("submitted_at").values("pk", "submitted_at", "reference")[:20],
        },
    )


def draft_response(request, member, case):
    draft = forms.Draft(
        request.POST if request.method == "POST" else None,
        request.FILES or None,
        instance=case,
        initial={} if case.pk else {"category": request.GET.get("category")},
    )
    if draft.is_valid():
        creating = not case.pk
        try:
            with transaction.atomic():
                if not creating:
                    case.version += 1
                draft.save()
                if draft.cleaned_data["upload"]:
                    attach(member.user, case, draft.cleaned_data["upload"], "specification")
                audit(member.user, "case_saved", case)
        except ValidationError as exc:
            if creating:
                case.pk = None
            draft.add_error("upload", exc)
        else:
            messages.success(
                request,
                tr(
                    "Draft saved. You can return to it before submitting.",
                    "Brouillon enregistré. Vous pouvez le modifier avant l’envoi.",
                ),
            )
            return redirect(case)
    return render(
        request,
        "cases/draft.html",
        {"draft": draft, "case": case, "version": request.POST.get("version", case.version)},
        status=422 if draft.is_bound else 200,
    )


@require_http_methods(["GET", "POST"])
def new(request):
    member = require(request, "client")
    return draft_response(
        request, member, Case(author=member.user, organization=member.organization)
    )


def change_case(request, member, case, action, context):
    if action == "submit":
        services.submit(case, member, request.POST.get("confirm") == "on")
    elif action in ("line", "remove") and case.status == "draft":
        if action == "remove":
            get_object_or_404(
                case.items,
                pk=submitted_pk(request.POST.get("item")),
            ).delete()
        else:
            line = context["line"] = forms.Line(request.POST)
            if not line.is_valid():
                raise ValidationError(
                    tr("Check the additional item.", "Vérifiez l’article complémentaire.")
                )
            line.instance.case = case
            line.save()
        case.version += 1
        case.save()
        audit(member.user, "case_item_" + action, case)
    elif action == "assign" and member.role == "officer" and case.status == "review":
        assignment = context["assignment"] = forms.Assignment(member, case, request.POST)
        if not assignment.is_valid():
            raise ValidationError(tr("Check the assignment.", "Vérifiez l’affectation."))
        services.assign(case, member, assignment.cleaned_data)
    else:
        form = forms.Action(request.POST)
        if not form.is_valid():
            raise ValidationError([error for errors in form.errors.values() for error in errors])
        event = services.transition(case, member, action, form.cleaned_data)
        if action in {"note", "instruction", "plan", "delivery", "exception"} and request.FILES.get(
            "upload"
        ):
            doc = attach(member.user, event, request.FILES["upload"], action)
            if doc.status != "cleared":
                raise ValidationError(
                    tr(
                        "Use an attachment that passes file checks.",
                        "Joignez un document qui satisfait aux contrôles.",
                    )
                )
        if action == "file":
            if not request.FILES.get("upload"):
                raise ValidationError(tr("Choose a document.", "Choisissez un document."))
            attach(member.user, case, request.FILES["upload"], "shared")


@require_http_methods(["GET", "POST"])
@transaction.atomic
def detail(request, pk):
    member = require(request, "client", *services.STAFF)
    scoped = services.visible_cases(member)
    if member.role in ("evaluator", "approver"):
        get_object_or_404(scoped, pk=pk)
        return redirect(f"/{request.lang}/sourcing/case/{pk}/")
    if request.method == "POST":
        scoped = scoped.select_for_update()
    case = get_object_or_404(scoped, pk=pk)
    context = {"case": case}
    status = 200
    if request.method == "POST":
        action = request.POST.get("action")
        version = request.POST.get("version")
        if (
            action == "submit"
            and member.role == "client"
            and case.reference
            and version == str(case.submission_version)
        ):
            return redirect(case)
        if version != str(case.version):
            context["conflict"] = True
            return render(request, "cases/conflict.html", context, status=409)
        if action == "save" and case.status == "draft":
            return draft_response(request, member, case)
        try:
            with transaction.atomic():
                change_case(request, member, case, action, context)
        except ValidationError as exc:
            case.refresh_from_db()
            context["errors"] = exc.messages
            status = 422
        else:
            if action == "assign" and case.officer_id != member.user_id:
                return redirect(f"/{request.lang}/cases/")
            return redirect(case)
    if case.status == "draft":
        if "edit" in request.GET and request.method == "GET":
            return draft_response(request, member, case)
        context.setdefault("line", forms.Line())
    if member.role == "officer" and case.status == "review":
        context.setdefault("assignment", forms.Assignment(member, case))
    history = case.events.select_related("actor")
    if member.role == "client":
        history = history.filter(released=True)
    history_page = Paginator(history, 25).get_page(request.GET.get("page"))
    events = {str(entry.pk): entry for entry in history_page}
    for doc in Document.objects.filter(
        content_type__app_label="cases", content_type__model="event", object_id__in=events.keys()
    ).defer("data"):
        events[doc.object_id].attachment = doc
    context.update(
        history=history_page,
        actions=services.allowed(case, member.role),
        documents=visible_documents(member, case),
    )
    return render(request, "cases/detail.html", context, status=status)


@require_http_methods(["GET", "POST"])
def workflows(request):
    member = require(request, "admin")
    form = forms.Rules(request.POST if request.method == "POST" else None)
    if form.is_valid():
        with transaction.atomic():
            form.instance.author = member.user
            form.instance.organization = member.organization
            audit(member.user, "workflow_published", form.save())
        return redirect(request.path)
    return render(
        request,
        "cases/rules.html",
        {
            "form": form,
            "history": Workflow.objects.filter(organization=member.organization).order_by("-pk"),
        },
    )


@require_http_methods(["GET", "POST"])
@transaction.atomic
def areas(request):
    """Add optional administrative units without breaking historical addresses."""
    from sitepages.models import Country, Place

    member = require(request, "admin")
    selected = request.GET.get("country", "")
    if request.method == "POST":
        Country.objects.select_for_update().filter(pk=request.POST.get("country")).first()
    form = forms.Area(
        request.POST if request.method == "POST" else None, initial={"country": selected}
    )
    if form.is_valid():
        area = form.save()
        audit(member.user, "area_added", area)
        messages.success(request, tr("Area added.", "Zone ajoutée."))
        return redirect(f"{request.path}?country={area.country_id}")
    places = Place.objects.select_related("parent").order_by(
        "country_id", "name_" + request.lang, "id"
    )
    if selected:
        places = places.filter(country_id=selected)
    return render(
        request,
        "cases/areas.html",
        {
            "form": form,
            "page": Paginator(places, 25).get_page(request.GET.get("page")),
            "countries": Country.objects.filter(place__isnull=False)
            .distinct()
            .order_by("name_" + request.lang),
        },
        status=422 if form.is_bound else 200,
    )
