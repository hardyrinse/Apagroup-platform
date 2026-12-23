"""Supplier records. Profile status is distinct from account activation."""

from django.conf import settings
from django.db import models

from core.i18n import tr


def statuses():
    return {
        "registered": tr("Registered", "Inscrit"),
        "submitted": tr("Documentation submitted", "Dossier déposé"),
        "reviewing": tr("Under review", "En cours d’examen"),
        "verified": tr("Verified", "Vérifié"),
        "rejected": tr("Rejected", "Rejeté"),
        "suspended": tr("Suspended", "Suspendu"),
    }


class SupplierProfile(models.Model):
    organization = models.OneToOneField(
        "accounts.Organization", on_delete=models.PROTECT, related_name="supplier_profile"
    )
    contact = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    registration_country = models.ForeignKey(
        "sitepages.Country", on_delete=models.PROTECT, related_name="registered_suppliers"
    )
    registration_number = models.CharField(max_length=100, blank=True)
    registered_address = models.CharField(max_length=320, blank=True)
    manufacturing = models.CharField(max_length=1000, blank=True)
    manufacturing_countries = models.ManyToManyField(
        "sitepages.Country", related_name="manufacturers", blank=True
    )
    distribution = models.CharField(max_length=1000, blank=True)
    experience = models.CharField(max_length=1600, blank=True)
    countries = models.ManyToManyField("sitepages.Country", related_name="suppliers")
    capabilities = models.ManyToManyField("sitepages.Taxon", related_name="suppliers")
    scope = models.CharField(max_length=1600)
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="reviews_assigned",
    )
    reviewer_grant = models.ForeignKey("accounts.Membership", null=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=16, default="registered", db_index=True)
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "registered",
                        "submitted",
                        "reviewing",
                        "verified",
                        "rejected",
                        "suspended",
                    ]
                ),
                name="valid_supplier_status",
            )
        ]

    @property
    def status_label(self):
        return statuses()[self.status]

    @property
    def can_edit(self):
        return self.status in ("registered", "rejected", "suspended")

    def __str__(self):
        return self.organization.name


def evidence_labels():
    return {
        "evidence": tr("Supporting document", "Justificatif"),
        "company_profile": tr("Company profile", "Présentation de l’entreprise"),
        "license": tr("Business license", "Licence professionnelle"),
        "certificate": tr("Certificate", "Certificat"),
    }


class Evidence(models.Model):
    """An immutable, dated submission with its own private document versions."""

    profile = models.ForeignKey(SupplierProfile, on_delete=models.PROTECT, related_name="evidence")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    description = models.CharField(max_length=300)
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]


class Review(models.Model):
    """One append-only history row per state change, including the exact evidence."""

    profile = models.ForeignKey(SupplierProfile, on_delete=models.PROTECT, related_name="history")
    evidence = models.ForeignKey(Evidence, null=True, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    previous = models.CharField(max_length=16)
    status = models.CharField(max_length=16)
    reason = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    version = models.PositiveIntegerField()

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["profile", "version"], name="supplier_review_version")
        ]

    @property
    def label(self):
        return statuses()[self.status]


class FollowUp(models.Model):
    profile = models.ForeignKey(SupplierProfile, on_delete=models.PROTECT, related_name="followups")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=500)
    due = models.DateField(db_index=True)
    outcome = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["completed_at", "due", "id"]
