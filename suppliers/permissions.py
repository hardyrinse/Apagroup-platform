"""Supplier staff with a personal prior interest cannot review even after switching."""

from django.db.models import Exists, OuterRef

from accounts.models import Membership

from .models import Evidence, SupplierProfile


def is_verifier(membership):
    return membership.role == "verifier" and membership.organization.kind == "staff"


def conflicts(user_id, organization_id):
    return Membership.objects.filter(user_id=user_id, organization_id=organization_id).exists()


def reviewer_active(profile):
    return (
        profile.reviewer_id
        and Membership.objects.filter(
            pk=profile.reviewer_grant_id,
            user_id=profile.reviewer_id,
            user__is_active=True,
            role="verifier",
            organization__kind="staff",
            active=True,
        ).exists()
        and not conflicts(profile.reviewer_id, profile.organization_id)
    )


def can_download(membership, parent, doc):
    if not isinstance(parent, Evidence) or doc.status != "cleared" or not membership.active:
        return False
    profile = parent.profile
    if membership.role == "supplier" and membership.organization.kind == "supplier":
        return membership.organization_id == profile.organization_id
    return (
        is_verifier(membership)
        and parent.review_set.filter(status="submitted").exists()
        and profile.reviewer_id == membership.user_id
        and profile.reviewer_grant_id == membership.pk
        and not conflicts(membership.user_id, profile.organization_id)
    )


def directory(membership):
    queryset = SupplierProfile.objects.filter(organization__kind="supplier").exclude(
        organization__memberships__user_id=membership.user_id
    )
    if is_verifier(membership):
        active = Membership.objects.filter(
            pk=OuterRef("reviewer_grant_id"),
            user_id=OuterRef("reviewer_id"),
            user__is_active=True,
            role="verifier",
            organization__kind="staff",
            active=True,
        )
        conflicts = Membership.objects.filter(
            user_id=OuterRef("reviewer_id"), organization_id=OuterRef("organization_id")
        )
        return queryset.exclude(status="registered").annotate(
            assigned=Exists(active) & ~Exists(conflicts)
        )
    if membership.role == "officer" and membership.organization.kind == "staff":
        return queryset.filter(status="verified")
    return queryset.none()
