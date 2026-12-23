import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import get_language

from .labels import EVENTS, KINDS, STATES, label


class Workflow(models.Model):
    """Append-only rules. Each assignment pins a version, including legacy defaults."""

    kind = models.CharField(max_length=20)
    require_plan = models.BooleanField(default=False)
    require_feedback = models.BooleanField(default=False)
    require_instruction = models.BooleanField(default=False)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    organization = models.ForeignKey("accounts.Organization", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def kind_label(self):
        return label(KINDS[self.kind])


class Case(models.Model):
    organization = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="cases"
    )
    staff = models.ForeignKey(
        "accounts.Organization", null=True, on_delete=models.PROTECT, related_name="+"
    )
    category = models.ForeignKey("sitepages.Taxon", null=True, blank=True, on_delete=models.PROTECT)
    country = models.ForeignKey(
        "sitepages.Country", null=True, blank=True, on_delete=models.PROTECT
    )
    place = models.ForeignKey("sitepages.Place", blank=True, null=True, on_delete=models.PROTECT)
    assignment_country = models.ForeignKey(
        "sitepages.Country", blank=True, null=True, related_name="+", on_delete=models.PROTECT
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    reference = models.CharField(max_length=24, unique=True, null=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    unit = models.CharField(max_length=40, blank=True)
    submission_version = models.PositiveIntegerField(null=True)

    version = models.PositiveIntegerField(default=1)
    workflow = models.ForeignKey(Workflow, on_delete=models.PROTECT, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    description = models.TextField(blank=True, max_length=6000)
    destination = models.CharField(max_length=300, blank=True)
    due_date = models.DateField(null=True, blank=True, db_index=True)
    budget = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    kind = models.CharField(max_length=20, default="sourcing")
    status = models.CharField(max_length=20, default="draft", db_index=True)
    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="handled_cases"
    )
    evaluator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )

    @property
    def status_label(self):
        return label(STATES[self.status])

    @property
    def kind_label(self):
        return label(KINDS[self.kind])

    def get_absolute_url(self):
        return f"/{get_language()}/cases/{self.pk}/"

    @property
    def category_label(self):
        return self.category.label(get_language()) if self.category else "—"

    @property
    def country_label(self):
        return self.country.label(get_language()) if self.country else "—"

    def allocate_reference(self):
        self.reference = "APA-" + uuid.uuid4().hex[:16].upper()

    class Meta:
        indexes = [
            models.Index(fields=["organization", "status", "-updated_at"]),
            models.Index(fields=["officer", "status", "-updated_at"]),
        ]


class Item(models.Model):
    case = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=400)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit = models.CharField(max_length=40)


class Event(models.Model):
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=24)
    before = models.CharField(max_length=20)
    after = models.CharField(max_length=20)
    text = models.TextField(blank=True)
    released = models.BooleanField(default=False)
    milestone_date = models.DateField(null=True)

    @property
    def title(self):
        return label(EVENTS[self.action])

    class Meta:
        ordering = ["-pk"]
        indexes = [models.Index(fields=["case", "released", "-id"])]
