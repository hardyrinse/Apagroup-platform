"""Account scope and revocable identity bindings."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

STAFF_ROLES = {
    "verifier": ("Verification", "Vérification"),
    "officer": ("Procurement", "Achats"),
    "evaluator": ("Evaluation", "Évaluation"),
    "approver": ("Internal approval", "Approbation interne"),
    "editor": ("Content", "Contenu"),
    "business": ("Business development", "Développement commercial"),
    "analyst": ("Analytics", "Analyses"),
    "auditor": ("Audit", "Audit"),
    "admin": ("System administrator", "Administration système"),
}

ROLES = {
    "client": ("Client", "Client"),
    "supplier": ("Supplier", "Fournisseur"),
    **STAFF_ROLES,
}


def valid_roles(kind):
    if kind == "staff":
        return tuple(STAFF_ROLES)
    return (kind,) if kind in ("supplier", "client") else ()


class Organization(models.Model):
    name = models.CharField(max_length=140)
    kind = models.CharField(
        max_length=10,
        choices=[("staff", "Staff"), ("client", "Client"), ("supplier", "Supplier")],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="memberships", on_delete=models.PROTECT
    )
    organization = models.ForeignKey(
        Organization, related_name="memberships", on_delete=models.PROTECT
    )
    role = models.CharField(max_length=20, choices=[(k, v[0]) for k, v in ROLES.items()])
    active = models.BooleanField(default=True)
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "organization"), name="unique_user_org")
        ]
        indexes = [models.Index(fields=("role", "active"))]

    def clean(self):
        if self.organization_id and self.role not in valid_roles(self.organization.kind):
            raise ValidationError({"role": "The role does not match this organization."})


class Preference(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="preference", on_delete=models.CASCADE
    )
    locale = models.CharField(
        max_length=2, choices=[("en", "English"), ("fr", "Français")], default="en"
    )
    email = models.BooleanField(default=True)
    phone = models.CharField(max_length=32, blank=True)
    title = models.CharField(max_length=100, blank=True)
    notice = models.CharField(max_length=40, blank=True)
    accepted_at = models.DateTimeField(null=True)
    generation = models.PositiveIntegerField(default=0)


class AttemptBucket(models.Model):
    key = models.CharField(primary_key=True, max_length=64)
    started = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)


class Challenge(models.Model):
    """One active challenge per account and purpose, shared across workers."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    nonce = models.UUIDField(unique=True)
    digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    purpose = models.CharField(max_length=10)
    destination = models.CharField(max_length=512, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "purpose"), name="unique_user_challenge")
        ]


class ClientProfile(models.Model):
    organization = models.OneToOneField(
        Organization, on_delete=models.PROTECT, related_name="client_profile"
    )
    contact = models.CharField(max_length=140)
    email = models.EmailField()
    country = models.ForeignKey("sitepages.Country", on_delete=models.PROTECT)
    address = models.TextField(max_length=450, blank=True)
    department = models.CharField(max_length=140, blank=True)
    version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
