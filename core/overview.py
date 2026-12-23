"""Workspace metrics share the same query scopes as the linked views."""

from django.db.models import Count

from accounts.access import orgs
from accounts.models import Membership
from cases.labels import STATES, label
from cases.services import STAFF, visible_cases
from core.i18n import tr
from operations.models import Delivery
from suppliers.models import statuses
from suppliers.permissions import directory


def metrics(member):
    rows = []
    if member.role == "admin":
        users = Membership.objects.filter(organization__in=orgs(member))
        for role, title in [
            ("", tr("User accounts", "Comptes utilisateurs")),
            ("client", tr("Client accounts", "Comptes clients")),
            ("supplier", tr("Supplier accounts", "Comptes fournisseurs")),
        ]:
            selection = users.filter(role=role) if role else users
            rows.append(
                (
                    title,
                    selection.values("user_id").distinct().count(),
                    "accounts/access/?role=" + role,
                )
            )
    elif member.role == "client" or member.role in STAFF:
        counts = visible_cases(member).values("status").annotate(n=Count("id")).order_by("status")
        rows.extend(
            (label(STATES[r["status"]]), r["n"], "cases/?status=" + r["status"]) for r in counts
        )
    elif member.role == "verifier":
        names = statuses()
        rows.extend(
            (names[r["status"]], r["n"], "relations/?status=" + r["status"])
            for r in directory(member).values("status").annotate(n=Count("pk")).order_by("status")
        )
    return rows


def recent(member):
    from operations.services import current

    events = (
        Delivery.objects.filter(membership=member, role=member.role, channel="app", state="sent")
        .select_related("membership__user", "membership__organization")
        .order_by("-sent_at")[:5]
    )
    return [event for event in events if current(event)]
