"""Case policies and state changes. Called inside locked form transactions."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.utils import timezone

from accounts.models import Membership
from core.i18n import tr
from core.models import Document
from operations.services import audit, notify

from .labels import EVENTS
from .models import Case, Event, Workflow

STAFF = ("officer", "evaluator", "approver")
TERMINAL = ("closed", "cancelled")


def visible_cases(member):
    if member and member.active and member.user.is_active:
        if member.role == "client" and member.organization.kind == "client":
            return Case.objects.filter(organization=member.organization)
        if member.role in STAFF and member.organization.kind == "staff":
            return Case.objects.exclude(status="draft").filter(
                staff=member.organization, **{member.role: member.user}
            )
    return Case.objects.none()


def eligible_intake(case):
    # Prefer the lowest open caseload. No claimant may represent this client.
    return (
        Membership.objects.filter(
            active=True, role="officer", organization__kind="staff", user__is_active=True
        )
        .exclude(user__memberships__organization=case.organization)
        .annotate(
            workload=Count(
                "user__handled_cases", filter=~Q(user__handled_cases__status__in=TERMINAL)
            )
        )
        .order_by("workload", "pk")
        .first()
    )


def queue(member):
    if member.role != "officer" or member.organization.kind != "staff":
        return Case.objects.none()
    return Case.objects.filter(status="submitted", officer=None, staff=None).exclude(
        organization__memberships__user=member.user
    )


def record(case, member, action, before, text="", released=True, date=None):
    case.version += 1
    case.save()
    event = Event.objects.create(
        case=case,
        actor=member.user,
        action=action,
        before=before,
        after=case.status,
        text=text,
        released=released,
        milestone_date=date,
    )
    audit(member.user, "case_" + action, case, f"{before} -> {case.status}")
    recipients = set()
    if released:
        recipients.update(
            m.user
            for m in case.organization.memberships.select_related("user").filter(
                active=True, role="client", user__is_active=True
            )
        )
    if case.officer_id:
        recipients.add(case.officer)
    if case.evaluator_id and action in ("assign", "start", "cancel"):
        recipients.update((case.evaluator, case.approver))
    if action != "submit":
        recipients.discard(member.user)
    for recipient in recipients:
        notify(recipient, f"case_{action}_{event.pk}", case, *EVENTS[action])
    return event


def submit(case, member, confirmed):
    if member.role != "client" or case.status != "draft":
        raise PermissionDenied
    if not confirmed:
        raise ValidationError(tr("Confirm the saved request.", "Confirmez la demande enregistrée."))
    if not all(
        [
            case.description,
            case.category_id,
            case.country_id,
            case.destination,
            case.quantity,
            case.unit,
            case.due_date,
        ]
    ):
        raise ValidationError(
            tr(
                "Complete the need, quantity, unit, destination and date.",
                "Complétez le besoin, la quantité, l’unité, la destination et la date.",
            )
        )
    if not case.category.active or case.due_date < timezone.localdate():
        raise ValidationError(
            tr(
                "Choose an active service and a current or future date.",
                "Choisissez un service actif et une date non passée.",
            )
        )
    current_spec = Document.objects.for_object(case).filter(classification="specification").first()
    if current_spec and current_spec.status != "cleared":
        raise ValidationError(
            tr(
                "Specifications must clear file checks before submission.",
                "Les fichiers doivent être validés avant l’envoi.",
            )
        )
    case.status = "submitted"
    case.submission_version = case.version
    case.submitted_at = timezone.now()
    case.allocate_reference()
    route = eligible_intake(case)
    if route:
        case.officer, case.staff = route.user, route.organization
    record(case, member, "submit", "draft")


def assign(case, member, data):
    if member.role != "officer" or case.status != "review":
        raise PermissionDenied
    case.kind = data["kind"]
    case.assignment_country = data.get("assignment_country") or case.country
    for role in STAFF:
        setattr(case, role, data[role].user if data[role] else None)
    case.workflow = (
        Workflow.objects.filter(organization=member.organization, kind=case.kind)
        .order_by("-pk")
        .first()
    )
    case.status = "assigned"
    record(case, member, "assign", "review")
    audit(
        member.user,
        "case_team",
        case,
        ",".join(f"{role}={getattr(case, role + '_id')}" for role in STAFF),
    )


# Reused by both authorization and templates. No action implicitly confers award authority.
TRANSITIONS = {
    ("officer", "submitted"): {"review": "review", "cancel": "cancelled"},
    ("officer", "review"): {"clarify": "clarification", "cancel": "cancelled"},
    ("officer", "assigned"): {"start": "active", "cancel": "cancelled"},
    ("officer", "active"): {
        "instruction": "active",
        "plan": "active",
        "delivery": "active",
        "exception": "active",
        "complete": "completed",
    },
    ("officer", "completed"): {"close": "closed"},
    ("client", "submitted"): {"cancel": "cancelled"},
    ("client", "review"): {"cancel": "cancelled"},
    ("client", "clarification"): {"reply": "review", "cancel": "cancelled"},
    ("client", "completed"): {"feedback": "completed"},
}


def allowed(case, role):
    actions = TRANSITIONS.get((role, case.status), {}).copy()
    if case.status not in ("draft", *TERMINAL):
        if role in ("client", "officer"):
            actions.update(message=case.status, file=case.status)
        if role == "officer":
            actions["note"] = case.status
    return actions


def enforce_delivery(case, action):
    from sourcing.services import can_deliver

    if not can_deliver(case):
        raise ValidationError(
            tr("Internal review is still pending.", "La validation interne reste en attente.")
        )
    if action == "instruction":
        return
    require_instruction = case.kind == "sourcing" or (
        case.workflow and case.workflow.require_instruction
    )
    if require_instruction and not case.events.filter(action="instruction").exists():
        raise ValidationError(
            tr(
                "Record the independent instruction first.",
                "Consignez d’abord l’instruction indépendante.",
            )
        )
    if action == "complete":
        if (
            case.workflow
            and case.workflow.require_plan
            and not case.events.filter(action="plan").exists()
        ):
            raise ValidationError(
                tr("A planned milestone is required.", "Un jalon prévu est obligatoire.")
            )
        if case.kind == "sourcing" and not case.events.filter(action="delivery").exists():
            raise ValidationError(
                tr("Record the actual delivery first.", "Consignez la livraison effective.")
            )


def transition(case, member, action, data):
    before = case.status
    permitted = allowed(case, member.role)
    if action not in permitted:
        raise PermissionDenied
    text = data["text"]
    if action not in ("review", "start", "close", "file") and not text:
        raise ValidationError(tr("Add a message or reason.", "Ajoutez un message ou un motif."))
    dated = action in ("plan", "delivery", "exception")
    if dated and not data["date"]:
        raise ValidationError(tr("Specify a milestone date.", "Indiquez une date de jalon."))
    if action in ("instruction", "complete", "delivery"):
        enforce_delivery(case, action)
    if (
        action == "close"
        and case.workflow
        and case.workflow.require_feedback
        and not case.events.filter(action="feedback").exists()
    ):
        raise ValidationError(
            tr("Wait for the client’s completion review.", "Attendez l’avis du client.")
        )
    if action == "complete":
        case.completed_at = timezone.now()
    case.status = permitted[action]
    # Release only explicitly shared milestones. Internal notes never go to the client.
    released = data["release"] if dated else action not in ("note", "instruction")
    return record(
        case,
        member,
        action,
        before,
        text if action not in ("review", "start", "close", "file") else "",
        released,
        data["date"] if dated else None,
    )
