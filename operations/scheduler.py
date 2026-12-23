"""Derive reminders from current records, then validate again at delivery."""

from datetime import UTC, datetime, time, timedelta

from django.utils import timezone

from accounts.models import Membership
from cases.models import Case
from sitepages.models import Inquiry
from sourcing.models import RFQ, Invitation, Quote
from suppliers.models import FollowUp

from .models import DailySummary, Delivery, Policy
from .services import notify


def daily(team_id, today):
    """Snapshot the last complete UTC day. A later amendment never rewrites history."""
    end = datetime.combine(today, time.min, tzinfo=UTC)
    start = end - timedelta(days=1)
    cases = Case.objects.filter(staff_id=team_id)
    issued = RFQ.objects.filter(case__staff_id=team_id)
    # Only count receipts within scope. Never select technical or financial values.
    DailySummary.objects.get_or_create(
        team_id=team_id,
        day=start.date(),
        defaults={
            "requests": lambda: cases.filter(submitted_at__gte=start, submitted_at__lt=end).count(),
            "completed": lambda: cases.filter(
                completed_at__gte=start, completed_at__lt=end
            ).count(),
            "consultations": lambda: issued.filter(issued__gte=start, issued__lt=end).count(),
            "received": lambda: Quote.objects.filter(
                invitation__rfq__in=issued, submitted__gte=start, submitted__lt=end
            ).count(),
        },
    )


def schedule():
    now = timezone.now()
    today = now.date()
    policy = Policy.objects.filter(pk=1).first() or Policy()
    members = Membership.objects.filter(active=True, user__is_active=True).select_related("user")
    invites = (
        Invitation.objects.filter(
            issued__isnull=False,
            rfq__status="open",
            rfq__closes__gt=now,
            rfq__closes__lte=now + timedelta(hours=policy.lead_hours),
            quote__isnull=True,
            supplier__supplier_profile__status="verified",
        )
        .select_related("rfq")
        .only("supplier_id", "rfq__closes")
    )
    for item in invites.iterator():
        key = f"deadline:{item.rfq.closes.isoformat()}"
        recipients = members.filter(role="supplier", organization_id=item.supplier_id)
        for recipient in recipients:
            # A template change must not re-send reminders for the same deadline.
            if not Delivery.objects.filter(
                resource=item._meta.label_lower,
                object_id=str(item.pk),
                event=key,
                membership=recipient,
            ).exists():
                notify(
                    recipient.user,
                    key,
                    item,
                    policy.reminder_en,
                    policy.reminder_fr,
                    version=policy.version,
                )
    tasks = (
        (
            Case.objects.filter(due_date__lt=today, officer__isnull=False).exclude(
                status__in=["completed", "closed", "cancelled", "draft"]
            ),
            "officer",
            "due_date",
        ),
        (
            Inquiry.objects.filter(due_date__lt=today, owner__isnull=False).exclude(
                status="closed"
            ),
            "owner",
            "due_date",
        ),
        (FollowUp.objects.filter(due__lt=today, outcome=""), "owner", "due"),
    )
    for rows, owner, due in tasks:
        for row in rows.select_related(owner).only(owner, due).iterator():
            notify(
                getattr(row, owner),
                f"overdue:{getattr(row, due)}:{today}",
                row,
                "A task is overdue. Review your queue.",
                "Une tâche est en retard. Consultez votre liste de tâches.",
            )
    if policy.daily_summary:
        summarized = set()
        for member in members.filter(role="analyst", organization__kind="staff"):
            if member.organization_id not in summarized:
                daily(member.organization_id, today)
                summarized.add(member.organization_id)
            notify(
                member.user,
                f"summary:{today}",
                member,
                "Your daily operations report is available in Analytics.",
                "Votre rapport quotidien est disponible dans les analyses.",
            )
