from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch
from django.db.models.functions import Now
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from core.i18n import tr
from core.models import Document

from . import forms, services
from .models import RFQ, Line, Quote
from .permissions import (
    active,
    assignments,
    can_compare,
    document,
    invitations,
    suppliers,
)


def link_documents(rows, model, parent_id):
    # Resolve only the last version for each submitted parent in one batched query.
    pending = {str(parent_id(row)): row for row in rows}
    for doc in (
        Document.objects.filter(
            content_type__app_label="sourcing",
            content_type__model=model,
            object_id__in=pending.keys(),
        )
        .defer("data")
        .order_by("-version")
    ):
        if row := pending.pop(doc.object_id, None):
            row.attachment = doc


def stage(rfq, external=False):
    if rfq.status == "superseded":
        return tr("Withdrawn · revised", "Retirée · révisée")
    if rfq.status == "open" and rfq.now < rfq.closes:
        return tr("Open for quotations", "Dépôt ouvert")
    if external or rfq.status == "open":
        return tr("Closed", "Clôturée")
    return {
        "draft": tr("Awaiting approval", "À approuver"),
        "approved": tr("Ready to issue", "À diffuser"),
        "opened": tr("Opened for evaluation", "Ouverte pour évaluation"),
        "review": tr("Internal review", "Examen interne"),
        "decided": tr("Internal decision recorded", "Décision interne enregistrée"),
        "archived": tr("Archived", "Archivée"),
    }[rfq.status]


@require_safe
def index(request, case_id=None):
    member = active(request.membership)
    case = None
    if member.role == "supplier" and not case_id:
        records = (
            invitations(member)
            .select_related("rfq")
            .annotate(now=Now(), received=Count("quote"))
            .defer("draft")
            .order_by("-issued", "-pk")
        )
    elif member.role in {"officer", "evaluator", "approver"}:
        assigned = assignments(member)
        records = (
            RFQ.objects.filter(case__in=assigned)
            .select_related("case")
            .annotate(now=Now())
            .order_by("-pk")
        )
        if case_id:
            case = get_object_or_404(assigned, pk=case_id)
            records = records.filter(case=case)
    else:
        raise Http404
    page = Paginator(records, 20).get_page(request.GET.get("page"))
    for obj in page:
        if member.role == "supplier":
            obj.rfq.now = obj.now
            obj.label = stage(obj.rfq, external=True)
        else:
            obj.label = stage(obj)
    return render(
        request,
        "sourcing/index.html",
        {
            "page": page,
            "case": case,
            "can_create": case and not case.events.filter(action="instruction").exists(),
        },
    )


@require_http_methods(["GET", "POST"])
def compose(request, case_id=None, pk=None):
    member = active(request.membership)
    if member.role != "officer":
        raise Http404
    scope = assignments(member).filter(status="active")
    previous = None
    initial = {}
    items = None
    if pk:
        previous = get_object_or_404(
            RFQ, pk=pk, case__in=scope, status__in=["open", "approved", "draft"]
        )
        case = previous.case
        initial = {
            "terms": previous.terms,
            "criteria": previous.criteria,
            "closes": previous.closes,
            "opens": previous.opens,
            "recipients": list(previous.invitations.values_list("supplier_id", flat=True)),
        }
        items = list(previous.lots.values("description", "quantity", "unit"))
    else:
        case = get_object_or_404(scope, pk=case_id)
    data = request.POST if request.method == "POST" else None
    form = forms.IssueForm(
        data, request.FILES or None, initial=initial, suppliers=suppliers(), amending=bool(pk)
    )
    lots = forms.Lots(data, initial=items)
    if data is not None and form.is_valid() and lots.is_valid():
        try:
            rfq = services.draft(member, case.pk, form, lots, previous)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            return redirect("sourcing:detail", request.lang, rfq.pk)
    return render(
        request,
        "sourcing/compose.html",
        {"case": case, "form": form, "lots": lots, "previous": previous},
    )


@require_http_methods(["GET", "POST"])
def detail(request, pk):
    member = active(request.membership)
    rfq = get_object_or_404(RFQ.objects.annotate(now=Now()), pk=pk, case__in=assignments(member))
    if request.method == "POST":
        try:
            services.transition(member, rfq, request.POST, request.FILES.get("attachment"))
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            return redirect("sourcing:detail", request.lang, rfq.pk)
    context = {
        "rfq": rfq,
        "stage": stage(rfq),
        "spec": document(rfq),
        "invitees": rfq.invitations.defer("draft")
        .select_related("supplier")
        .annotate(received=Count("quote")),
        "can_revise": rfq.status in {"draft", "approved"}
        or (rfq.status == "open" and rfq.now < rfq.closes),
    }
    if can_compare(member, rfq):
        # Only load any offer fields after the authorized opening.
        quotes = (
            Quote.objects.filter(invitation__rfq=rfq)
            .select_related("invitation__supplier")
            .prefetch_related(Prefetch("lines", queryset=Line.objects.select_related("lot")))
            .order_by("currency", "receipt")
        )
        reviews = rfq.evaluations.select_related("proposal", "evaluator", "approver")
        link_documents(quotes, "invitation", lambda quote: quote.invitation_id)
        link_documents(reviews, "evaluation", lambda review: review.pk)
        context.update(
            compare=True,
            quotes=quotes,
            reviews=reviews,
        )
    return render(request, "sourcing/detail.html", context)


@require_http_methods(["GET", "POST"])
def respond(request, pk):
    member = active(request.membership)
    invitation = get_object_or_404(
        invitations(member).select_related("rfq").annotate(now=Now()), pk=pk
    )
    rfq = invitation.rfq
    rfq.now = invitation.now
    lots = list(rfq.lots.all())
    data = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "save":
            data = request.POST
        elif (
            action != "submit"
            or set(request.POST) - {"action", "version", "csrfmiddlewaretoken"}
            or request.FILES
        ):
            raise Http404
    form = forms.QuoteForm(
        data,
        request.FILES or None,
        lots=lots,
        initial={**invitation.draft, "version": invitation.version},
    )
    if request.method == "POST" and (data is None or form.is_valid()):
        try:
            services.offer(
                member,
                invitation,
                request.POST if data is None else form.cleaned_data,
                submit=data is None,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        else:
            if data is not None:
                messages.success(
                    request,
                    tr(
                        "Draft saved. Review it before submission.",
                        "Brouillon enregistré. Vérifiez-le avant de soumettre.",
                    ),
                )
            return redirect("sourcing:respond", request.lang, pk)
    draft = invitation.draft
    prices = []
    if draft:
        for lot in lots:
            unit_price = Decimal(draft[f"price_{lot.pk}"])
            prices.append(
                {
                    "lot": lot,
                    "unit_price": unit_price,
                    "origin_id": draft.get(f"origin_{lot.pk}"),
                    "manufacture_id": draft.get(f"manufacture_{lot.pk}"),
                    "subtotal": unit_price * lot.quantity,
                }
            )
    receipt = Quote.objects.filter(invitation=invitation).first()
    return render(
        request,
        "sourcing/respond.html",
        {
            "rfq": rfq,
            "stage": stage(rfq, external=True),
            "spec": document(rfq),
            "receipt": receipt,
            "available": not receipt and rfq.status == "open" and rfq.now < rfq.closes,
            "form": form,
            "invitation": invitation,
            "attachment": document(invitation),
            "prices": prices,
            "total": sum(row["subtotal"] for row in prices),
            "draft": draft,
        },
    )
