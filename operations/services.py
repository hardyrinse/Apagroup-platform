"""Write the audit index and the per-recipient delivery ledger inside business transactions."""

from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, Delivery, Policy


def audit(actor, action, target, reason=""):
    return AuditEvent.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        resource=target._meta.label_lower,
        object_id=str(target.pk),
        reason=reason,
    )


def case_scope(membership):
    if membership.role == "client":
        return {"organization_id": membership.organization_id}
    if membership.role in {"officer", "approver", "evaluator"}:
        return {f"{membership.role}_id": membership.user_id, "staff_id": membership.organization_id}
    return {"pk__isnull": True}


def eligible(member, resource, pk, event):
    """Check all references from fresh rows. Never retrieve prices or invitation drafts."""
    from accounts.models import valid_roles
    from cases.models import Case
    from sitepages.models import Inquiry
    from sourcing.models import RFQ, Invitation
    from suppliers.models import FollowUp, SupplierProfile

    if (
        not member.active
        or not member.user.is_active
        or member.role not in valid_roles(member.organization.kind)
    ):
        return False
    uid, org, role = member.user_id, member.organization_id, member.role
    now = timezone.now()
    if resource == "accounts.membership":
        return str(member.pk) == pk and (
            not event.startswith("summary:")
            or (
                role == "analyst"
                and event == f"summary:{now.date()}"
                and Policy.objects.filter(pk=1, daily_summary=True).exists()
            )
        )
    if resource == "cases.case":
        cases = Case.objects.filter(pk=pk, **case_scope(member))
        if event.startswith("overdue:"):
            return cases.filter(due_date__lt=now.date(), due_date__isnull=False).exclude(
                status__in=["completed", "closed", "cancelled"]
            ).filter(due_date=event.split(":")[1]).exists() and event.endswith(f":{now.date()}")
        return cases.exists()
    if resource == "sourcing.rfq" and role in {"officer", "evaluator", "approver"}:
        return RFQ.objects.filter(
            pk=pk, case__in=Case.objects.filter(**case_scope(member))
        ).exists()
    if resource == "sourcing.invitation" and role == "supplier":
        invitation = Invitation.objects.filter(
            pk=pk,
            supplier_id=org,
            issued__isnull=False,
            supplier__supplier_profile__status="verified",
        )
        if event == "invited" or event.startswith("deadline:"):
            invitation = invitation.filter(
                rfq__case__status="active",
                rfq__status="open",
                rfq__closes__gt=now,
                quote__isnull=True,
            )
            if event.startswith("deadline:"):
                invitation = invitation.filter(rfq__closes=event.removeprefix("deadline:"))
        return invitation.exists()
    if resource == "suppliers.supplierprofile":
        if role == "supplier":
            return SupplierProfile.objects.filter(pk=pk, organization_id=org).exists()
        return (
            role == "verifier"
            and SupplierProfile.objects.filter(pk=pk, reviewer_id=uid, reviewer_grant=member)
            .exclude(organization__memberships__user_id=uid)
            .exists()
        )
    if resource == "suppliers.followup" and role == "verifier":
        records = FollowUp.objects.filter(
            pk=pk, owner_id=uid, profile__reviewer_id=uid, profile__reviewer_grant=member
        ).exclude(profile__organization__memberships__user_id=uid)
        if event.startswith("overdue:"):
            records = records.filter(due=event.split(":")[1], outcome="", due__lt=now.date())
            if not event.endswith(f":{now.date()}"):
                return False
        return records.exists()
    if resource == "sitepages.inquiry" and role == "business":
        records = Inquiry.objects.filter(pk=pk, owner_id=uid, owner_grant=member)
        if event.startswith("overdue:"):
            records = records.exclude(status="closed").filter(
                due_date=event.split(":")[1], due_date__lt=now.date()
            )
            if not event.endswith(f":{now.date()}"):
                return False
        return records.exists()
    return False


@transaction.atomic
def notify(user, event, target, en, fr, *, version=1):
    """An event ID denotes one occurrence on a given target. Use generic, safe text."""
    if user is None:
        return
    resource = target._meta.label_lower
    pk = str(target.pk)
    for member in user.memberships.filter(active=True).select_related("user", "organization"):
        if eligible(member, resource, pk, event):
            for channel in ("app", "email"):
                Delivery.objects.get_or_create(
                    membership=member,
                    role=member.role,
                    resource=resource,
                    object_id=pk,
                    event=event,
                    channel=channel,
                    version=version,
                    defaults={"en": en, "fr": fr},
                )


def current(job):
    member = job.membership
    return job.role == member.role and eligible(member, job.resource, job.object_id, job.event)


def send(job, user):
    """Pass a stable identifier to the mail adapter for downstream deduplication."""
    fr = job.locale == "fr"
    portal = f"/{job.locale}/operations/"
    origin = settings.SITE_URL
    msg = EmailMessage(
        "APA Group · Notification",
        f"{job.fr if fr else job.en}\n\n{origin}{portal}",
        to=[user.email],
        headers={"X-APA-Delivery": str(job.pk)},
    )
    return msg.send()


@transaction.atomic
def process_one():
    """Row lock per due job. SQLite development databases require IMMEDIATE transactions."""
    from accounts.models import Preference

    now = timezone.now()
    job = (
        Delivery.objects.select_for_update()
        .filter(state="pending", due__lte=now)
        .order_by("due", "pk")
        .first()
    )
    if not job:
        return False
    user = job.membership.user
    if not current(job):
        job.state = "cancelled"
    else:
        pref = Preference.objects.filter(user=user).first() or Preference()
        job.locale = pref.locale
        if job.channel == "email" and (
            not pref.email or not user.email or Policy.objects.filter(pk=1, mail=False).exists()
        ):
            job.state = "cancelled"
        else:
            job.attempts += 1
            try:
                if job.channel == "email" and send(job, user) != 1:
                    raise OSError("Backend declined delivery")
            except Exception:
                # Backend errors can contain addresses and message text. Never copy them to logs.
                if job.attempts >= 3:
                    job.state = "failed"
                else:
                    job.due = now + timedelta(minutes=2**job.attempts)
            else:
                job.state = "sent"
                job.sent_at = now
    job.save()
    return True


@transaction.atomic
def replay(actor, pk):
    job = Delivery.objects.select_for_update().filter(pk=pk, state="failed").first()
    if not job:
        return False
    job.state = "pending"
    job.attempts = 0
    job.due = timezone.now()
    job.save()
    audit(actor, "replay_delivery", job)
    return True
