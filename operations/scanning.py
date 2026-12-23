"""A blind batch request allows operators to retry the configured scanner only.

No user-facing document query or manual clearance operation is offered. Membership
and content are rechecked on either side of the external scan, outside DB locks.
"""

from hashlib import sha256
from pathlib import Path

from django.db import transaction

from core import files
from core.files import scanner_configured
from core.models import Document

from .models import Policy
from .services import audit


def authorized(policy):
    actor = policy.scan_requested_by
    return (
        actor is not None
        and actor.active
        and actor.role == "admin"
        and actor.organization.kind == "staff"
        and actor.user.is_active
        and scanner_configured()
    )


def rescan_one():
    """Return True when one file was attempted. An interrupted scan can safely repeat."""
    state = Policy.objects.filter(pk=1, scan_requested_by__isnull=False).first()
    if not state:
        return False

    doc = None
    if authorized(state):
        doc = (
            Document.objects.filter(
                status="quarantined", pk__gt=state.scan_cursor, pk__lte=state.scan_through
            )
            .order_by("pk")
            .first()
        )
    cleared = False
    if doc:
        data = bytes(doc.data)
        ext = Path(doc.original_name).suffix.lower()
        if ext in files.SIGNATURES and sha256(data).hexdigest() == doc.digest:
            cleared = files.scan(data, ext) == "cleared"

    with transaction.atomic():
        # Another worker may already have committed the same result.
        batch = (
            Policy.objects.select_for_update()
            .filter(
                pk=1,
                scan_requested_by=state.scan_requested_by,
                scan_cursor=state.scan_cursor,
                scan_through=state.scan_through,
            )
            .first()
        )
        if not batch:
            return False
        actor = batch.scan_requested_by.user
        permitted = authorized(batch)
        if not permitted or not doc:
            audit(actor, "rescan_finished" if permitted else "rescan_cancelled", batch)
            batch.scan_requested_by = None
            batch.save(update_fields=["scan_requested_by"])
            return False
        current = (
            Document.objects.select_for_update().filter(pk=doc.pk, status="quarantined").first()
        )
        if current:
            if cleared and sha256(bytes(current.data)).hexdigest() == current.digest == doc.digest:
                current.status = "cleared"
                current.save(update_fields=["status"])
            audit(actor, "rescan_" + current.status, current)
        batch.scan_cursor = doc.pk
        batch.save(update_fields=["scan_cursor"])
    return True
