"""Object-level scopes shared by detail pages, writes and file downloads."""

from django.http import Http404
from django.shortcuts import get_object_or_404

from accounts.models import Membership, Organization
from cases.models import Case
from core.models import Document

from .models import RFQ, Evaluation, Invitation


def active(member, lock=False):
    if not member:
        raise Http404
    members = Membership.objects.filter(
        pk=member.pk,
        user_id=member.user_id,
        user__is_active=True,
        active=True,
        role=member.role,
        organization_id=member.organization_id,
    )
    if lock:
        members = members.select_for_update(of=("self",))
    return get_object_or_404(members)


def assignments(member):
    if member.role not in {"officer", "evaluator", "approver"}:
        return Case.objects.none()
    return Case.objects.filter(
        staff_id=member.organization_id,
        kind="sourcing",
        **{member.role + "_id": member.user_id},
    )


def suppliers():
    return (
        Organization.objects.filter(
            kind="supplier",
            supplier_profile__status="verified",
            memberships__active=True,
            memberships__user__is_active=True,
            memberships__role="supplier",
        )
        .distinct()
        .order_by("name")
    )


def invitations(member):
    if member.role != "supplier":
        return Invitation.objects.none()
    return Invitation.objects.filter(
        issued__isnull=False,
        supplier_id=member.organization_id,
        supplier__supplier_profile__status="verified",
    )


def can_compare(member, rfq):
    if not rfq.opened:
        return False
    return member.role == "evaluator" or (
        member.role == "approver" and rfq.status in {"review", "decided", "archived"}
    )


def document(obj):
    return Document.objects.for_object(obj).order_by("-version").first()


def can_download(membership, parent, doc):
    member = active(membership)
    if isinstance(parent, RFQ):
        return (
            assignments(member).filter(pk=parent.case_id).exists()
            or invitations(member).filter(rfq=parent).exists()
        )
    if isinstance(parent, Evaluation):
        return (
            assignments(member).filter(pk=parent.rfq.case_id).exists()
            and can_compare(member, parent.rfq)
            and document(parent) == doc
        )
    if isinstance(parent, Invitation):
        if invitations(member).filter(pk=parent.pk).exists():
            return True
        return (
            assignments(member).filter(pk=parent.rfq.case_id).exists()
            and can_compare(member, parent.rfq)
            and hasattr(parent, "quote")
            and document(parent) == doc
        )
    return False
