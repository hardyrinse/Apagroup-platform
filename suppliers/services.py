"""Apply transitions only on a row locked by the calling transaction."""

from django.core.exceptions import PermissionDenied, ValidationError

from core.files import attach
from core.i18n import tr
from core.models import Document
from operations.services import audit, notify

from .models import Evidence, Review


def record(profile, user, status, evidence=None, reason=""):
    previous = profile.status
    profile.status = status
    profile.version += 1
    profile.save()
    Review.objects.create(
        profile=profile,
        evidence=evidence,
        actor=user,
        previous=previous,
        status=status,
        reason=reason,
        version=profile.version,
    )
    audit(user, f"supplier_{status}", profile)
    for membership in profile.organization.memberships.select_related("user").filter(
        active=True, role="supplier", user__is_active=True
    ):
        notify(
            membership.user,
            f"supplier_update_{profile.version}",
            profile,
            "Your supplier file has been updated. Check your status and next steps.",
            "Votre dossier fournisseur a été mis à jour. Consultez votre statut et les prochaines étapes.",
        )


def submit(profile, user, data):
    if not profile.can_edit:
        raise PermissionDenied
    if not profile.capabilities.exists() or profile.capabilities.filter(active=False).exists():
        raise ValidationError(
            tr(
                "Please update your capabilities.",
                "Veuillez actualiser vos domaines de compétence.",
            )
        )
    evidence = Evidence.objects.create(
        profile=profile,
        submitted_by=user,
        description=data["description"],
        snapshot={
            "organization": profile.organization.name,
            "country": profile.registration_country_id,
            "countries": list(profile.countries.values_list("code", flat=True)),
            "capabilities": list(profile.capabilities.values_list("code", flat=True)),
            "contact": profile.contact,
            "phone": profile.phone,
            "email": profile.email,
            "scope": profile.scope,
            "registration_number": profile.registration_number,
            "registered_address": profile.registered_address,
            "manufacturing": profile.manufacturing,
            "manufacturing_countries": list(
                profile.manufacturing_countries.values_list("code", flat=True)
            ),
            "distribution": profile.distribution,
            "experience": profile.experience,
            "certificate_scope": data["certificate_scope"],
            "valid_until": data["valid_until"].isoformat() if data["valid_until"] else "",
            "classifications": list(data["documents"]),
        },
    )
    docs = [attach(user, evidence, upload, kind) for kind, upload in data["documents"].items()]
    if any(doc.status != "cleared" for doc in docs):
        audit(user, "evidence_quarantined", evidence)
        return False
    profile.reviewer = None
    profile.reviewer_grant = None
    record(profile, user, "submitted", evidence)
    return True


def check_evidence(profile):
    event = profile.history.filter(status="submitted").first()
    if event is None or event.evidence is None:
        raise PermissionDenied
    docs = Document.objects.for_object(event.evidence)
    expected = event.evidence.snapshot.get("classifications", ["evidence"])
    actual = list(docs.filter(status="cleared").values_list("classification", flat=True))
    if not actual or sorted(actual) != sorted(expected) or docs.exclude(status="cleared").exists():
        raise PermissionDenied
    return event.evidence
