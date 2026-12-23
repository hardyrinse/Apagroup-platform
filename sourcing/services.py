"""Sourcing transitions. Serialize each case, then check eligibility and database time."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.functions import Now
from django.http import Http404
from django.shortcuts import get_object_or_404

from accounts.models import Membership
from cases.models import Case
from core.files import attach
from core.i18n import tr
from operations.services import audit, notify
from suppliers.models import SupplierProfile

from .models import RFQ, Evaluation, Invitation, Line, Lot, Quote
from .permissions import active, assignments, document, invitations, suppliers


def can_deliver(case):
    if case.kind == "advisory":
        return True
    current = case.rfqs.exclude(status="superseded")
    return current.exists() and not current.exclude(status__in=["decided", "archived"]).exists()


def db_time(case):
    # Separate statement *after* taking locks to avoid a stale statement timestamp.
    return Case.objects.annotate(instant=Now()).values_list("instant", flat=True).get(pk=case.pk)


def ensure(
    condition,
    en="This record changed. Reload to continue.",
    fr="Ce dossier a changé. Rechargez la page.",
):
    if not condition:
        raise ValidationError(tr(en, fr))


def eligible(org_ids, case):
    # No member of the client or assigned staff may quote on their own case.
    involved = Membership.objects.filter(organization=case.organization).values("user_id")
    team = [case.officer_id, case.approver_id, case.evaluator_id]
    related = Membership.objects.filter(organization_id__in=org_ids)
    ensure(
        not related.filter(user_id__in=team).exists()
        and not related.filter(user_id__in=involved).exists(),
        "The supplier has a member involved in this case.",
        "Un membre du fournisseur participe à cette mission.",
    )
    locked = (
        SupplierProfile.objects.select_for_update()
        .filter(organization_id__in=org_ids)
        .order_by("pk")
    )
    ensure(
        len(locked) == len(org_ids) and suppliers().filter(pk__in=org_ids).count() == len(org_ids),
        "Check supplier eligibility.",
        "Vérifiez l’admissibilité des fournisseurs.",
    )


def inform(invitation, event, en, fr):
    for membership in Membership.objects.filter(
        organization=invitation.supplier,
        role="supplier",
        active=True,
        user__is_active=True,
    ).select_related("user"):
        notify(membership.user, event, invitation, en, fr)


def cleared(parent):
    doc = document(parent)
    ensure(
        not doc or doc.status == "cleared",
        "A file is still in quarantine.",
        "Un fichier est encore en quarantaine.",
    )


def assigned(member, case_id, role):
    if member.role != role:
        raise Http404
    case = get_object_or_404(assignments(member).select_for_update(), pk=case_id)
    ensure(case.status == "active")
    return case


@transaction.atomic
def draft(member, case_id, form, lots, previous=None):
    member = active(member, lock=True)
    case = assigned(member, case_id, "officer")
    ensure(not case.events.filter(action="instruction").exists())
    ensure(form.is_valid() and lots.is_valid())
    data = form.cleaned_data
    orgs = {org.pk for org in data["recipients"]}
    eligible(orgs, case)
    if previous:
        previous = get_object_or_404(case.rfqs.select_for_update(), pk=previous.pk)
        ensure(previous.status in {"draft", "approved", "open"})
        if previous.status == "open":
            ensure(db_time(case) < previous.closes)
        previous.status = "superseded"
        previous.version += 1
        previous.save(update_fields=["status", "version"])
        audit(member.user, "rfq_superseded", previous)
        for old in previous.invitations.exclude(issued=None).defer("draft"):
            inform(
                old,
                "superseded",
                "A quotation request has been withdrawn for revision. Wait for a new invitation.",
                "Une consultation a été retirée pour révision. Attendez une nouvelle invitation.",
            )
    ensure(
        data["closes"] > db_time(case),
        "Choose a future closing time.",
        "Choisissez une date de clôture future.",
    )
    rfq = RFQ.objects.create(
        case=case,
        previous=previous,
        revision=previous.revision + 1 if previous else 1,
        creator=member.user,
        reason=data.get("reason", ""),
        terms=data["terms"],
        criteria=data["criteria"],
        closes=data["closes"],
        opens=data["opens"],
    )
    for lot in lots.cleaned_data:
        if lot and not lot["DELETE"]:
            Lot.objects.create(
                rfq=rfq,
                description=lot["description"],
                quantity=lot["quantity"],
                unit=lot["unit"],
            )
    ensure(rfq.lots.exists())
    Invitation.objects.bulk_create([Invitation(rfq=rfq, supplier_id=o) for o in orgs])
    if data["attachment"]:
        attach(member.user, rfq, data["attachment"], "specification")
        cleared(rfq)
    audit(member.user, "rfq_drafted", rfq)
    notify(
        case.approver,
        "request_issue",
        rfq,
        "Terms await internal approval.",
        "Des conditions attendent une validation interne.",
    )
    return rfq


# Required actor, source state, destination. Opening also requires effective closure.
TRANSITIONS = {
    "approve": ("approver", "draft", "approved"),
    "issue": ("officer", "approved", "open"),
    "open": ("evaluator", "open", "opened"),
    "evaluate": ("evaluator", "opened", "review"),
    "return": ("approver", "review", "opened"),
    "accept": ("approver", "review", "decided"),
    "archive": ("officer", "decided", "archived"),
}


@transaction.atomic
def transition(member, rfq, data, attachment=None):
    member = active(member, lock=True)
    action = data.get("action")
    if action not in TRANSITIONS:
        raise Http404
    role, source, target = TRANSITIONS[action]
    case = assigned(member, rfq.case_id, role)
    rfq = case.rfqs.select_for_update().get(pk=rfq.pk)
    ensure(source == rfq.status and str(rfq.version) == data.get("version"))
    actor = member.user
    if action in ("approve", "issue"):
        ensure(actor != rfq.creator if action == "approve" else actor != rfq.approved_by)
        cleared(rfq)
        invitees = list(rfq.invitations.defer("draft"))
        eligible([i.supplier_id for i in invitees], case)
        now = db_time(case)
        ensure(
            now < rfq.closes,
            "The deadline has passed. Revise the request.",
            "La date limite est dépassée. Révisez la consultation.",
        )
        if action == "approve":
            rfq.approved_by = actor
            notify(
                case.officer,
                "approved",
                rfq,
                "Terms approved for issue.",
                "Conditions approuvées pour diffusion.",
            )
        else:
            rfq.issued = now
            rfq.invitations.update(issued=now)
            for invitation in invitees:
                invitation.issued = now
                inform(
                    invitation,
                    "invited",
                    "New invitation to quote.",
                    "Nouvelle invitation à soumissionner.",
                )
            notify(
                case.evaluator,
                "issued",
                rfq,
                "A consultation is in progress.",
                "Une consultation est en cours.",
            )
    elif action == "open":
        now = db_time(case)
        ensure(
            now >= rfq.closes and now >= rfq.opens,
            "Offers remain sealed.",
            "Les offres restent scellées.",
        )
        rfq.opener = actor
        rfq.opened = now
    elif action != "archive":
        reason = data.get("reason", "").strip()
        ensure(0 < len(reason) <= 5000, "Document your reasons.", "Précisez vos motifs.")
        if action == "evaluate":
            proposal = None
            if data.get("proposal"):
                proposal = get_object_or_404(Quote, invitation__rfq=rfq, receipt=data["proposal"])
            evaluation = Evaluation.objects.create(
                rfq=rfq, evaluator=actor, rationale=reason, proposal=proposal
            )
            if attachment:
                attach(actor, evaluation, attachment, "evaluation")
                cleared(evaluation)
            notify(
                case.approver,
                f"evaluate_{rfq.version}",
                rfq,
                "Review the internal recommendation.",
                "Examinez la recommandation interne.",
            )
        else:
            review = rfq.evaluations.first()
            ensure(review and review.evaluator_id != member.user_id and not review.decision)
            review.reason = reason
            review.approver = actor
            review.decision = action
            review.decided = db_time(case)
            review.save()
            if action == "return":
                notify(
                    case.evaluator,
                    f"returned_{rfq.version}",
                    rfq,
                    "Please revise the evaluation.",
                    "Veuillez réviser l’évaluation.",
                )
            else:
                notify(
                    case.officer,
                    "internal_decision",
                    rfq,
                    "Internal decision recorded.",
                    "Décision interne enregistrée.",
                )
    rfq.status = target
    rfq.version += 1
    rfq.save()
    audit(actor, "rfq_" + action, rfq)
    return rfq


@transaction.atomic
def offer(member, invitation, data, submit=False):
    """Submit only an existing reviewed snapshot. Its version is the idempotency key."""
    member = active(member, lock=True)
    case = get_object_or_404(Case.objects.select_for_update(), pk=invitation.rfq.case_id)
    rfq = case.rfqs.select_for_update().get(pk=invitation.rfq_id)
    invitation = get_object_or_404(
        invitations(member).select_for_update(of=("self",)), pk=invitation.pk, rfq=rfq
    )
    eligible([member.organization_id], case)
    actor = member.user
    existing = Quote.objects.filter(invitation=invitation).first()
    if submit and existing:
        ensure(
            existing.author_id == actor.pk and str(existing.draft_version) == data.get("version")
        )
        return existing
    ensure(
        not existing
        and case.status == "active"
        and rfq.status == "open"
        and rfq.issued
        and invitation.issued
    )
    ensure(str(invitation.version) == str(data.get("version")))
    if not submit:
        if data.get("attachment"):
            attach(actor, invitation, data["attachment"], "quote")
        invitation.draft = {
            k: str(v) for k, v in data.items() if k not in {"version", "attachment"}
        }
        invitation.version += 1
        ensure(
            db_time(case) < rfq.closes,
            "The deadline has passed.",
            "La date limite est dépassée.",
        )
        invitation.save()
        audit(actor, "quote_draft", invitation)
        return invitation
    ensure(invitation.draft)
    cleared(invitation)
    draft = invitation.draft
    prices = [(lot, Decimal(draft[f"price_{lot.pk}"])) for lot in rfq.lots.all()]
    ensure(prices)
    now = db_time(case)
    ensure(
        now < rfq.closes,
        "The submission deadline has passed. Your quotation was not submitted.",
        "La date limite est dépassée. Votre offre n’a pas été déposée.",
    )
    quote = Quote.objects.create(
        invitation=invitation,
        author=actor,
        submitted=now,
        draft_version=invitation.version,
        currency=draft["currency"],
        tax=draft["tax"],
        freight=draft["freight"],
        lead_days=int(draft["lead_days"]),
        notes=draft["notes"],
    )
    Line.objects.bulk_create(
        [
            Line(
                quote=quote,
                lot=lot,
                unit_price=value,
                origin_id=draft.get(f"origin_{lot.pk}") or None,
                manufacture_id=draft.get(f"manufacture_{lot.pk}") or None,
            )
            for lot, value in prices
        ]
    )
    audit(actor, "quote_received", invitation)
    inform(invitation, "received", "Quotation received.", "Offre reçue.")
    notify(
        case.officer,
        f"quote_received_{invitation.pk}",
        rfq,
        "A quotation has been received.",
        "Une offre a été reçue.",
    )
    return quote
