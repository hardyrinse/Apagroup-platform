"""Every RFQ row is a revision. Issued terms and receipts are append-only."""

import uuid

from django.conf import settings
from django.db import models


def actor(**kwargs):
    return models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", **kwargs
    )


class RFQ(models.Model):
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT, related_name="rfqs")
    previous = models.OneToOneField(
        "self", null=True, on_delete=models.PROTECT, related_name="replacement"
    )
    revision = models.PositiveIntegerField(default=1)
    reason = models.CharField(max_length=500, blank=True)
    terms = models.TextField()
    criteria = models.TextField()
    closes = models.DateTimeField(db_index=True)
    opens = models.DateTimeField()
    created = models.DateTimeField(auto_now_add=True)
    creator = actor()
    approved_by = actor(null=True)
    issued = models.DateTimeField(null=True)
    opened = models.DateTimeField(null=True)
    opener = actor(null=True)
    status = models.CharField(max_length=16, default="draft", db_index=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(opens__gte=models.F("closes")),
                name="opens_after_deadline",
            )
        ]


class Lot(models.Model):
    rfq = models.ForeignKey(RFQ, on_delete=models.PROTECT, related_name="lots")
    description = models.CharField(max_length=260)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit = models.CharField(max_length=48)

    class Meta:
        ordering = ["id"]


class Invitation(models.Model):
    rfq = models.ForeignKey(RFQ, on_delete=models.PROTECT, related_name="invitations")
    supplier = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="invitations"
    )
    issued = models.DateTimeField(null=True)
    draft = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=0)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["rfq", "supplier"], name="unique_supplier_per_revision")
        ]


class Quote(models.Model):
    invitation = models.OneToOneField(Invitation, on_delete=models.PROTECT, related_name="quote")
    receipt = models.UUIDField(default=uuid.uuid4, unique=True)
    submitted = models.DateTimeField(db_index=True)
    author = actor()
    draft_version = models.PositiveIntegerField()
    currency = models.CharField(max_length=3)
    tax = models.CharField(max_length=240)
    freight = models.CharField(max_length=240)
    lead_days = models.PositiveIntegerField()
    notes = models.TextField(blank=True)

    @property
    def total(self):
        return sum(line.subtotal for line in self.lines.all())


class Line(models.Model):
    quote = models.ForeignKey(Quote, on_delete=models.PROTECT, related_name="lines")
    lot = models.ForeignKey(Lot, on_delete=models.PROTECT)
    origin = models.ForeignKey(
        "sitepages.Country", related_name="+", on_delete=models.PROTECT, null=True
    )
    manufacture = models.ForeignKey(
        "sitepages.Country", related_name="+", on_delete=models.PROTECT, null=True
    )
    unit_price = models.DecimalField(max_digits=14, decimal_places=4)

    class Meta:
        ordering = ["lot_id"]
        constraints = [models.UniqueConstraint(fields=["quote", "lot"], name="unique_quote_lot")]

    @property
    def subtotal(self):
        return self.unit_price * self.lot.quantity


class Evaluation(models.Model):
    rfq = models.ForeignKey(RFQ, on_delete=models.PROTECT, related_name="evaluations")
    proposal = models.ForeignKey(Quote, null=True, on_delete=models.PROTECT)
    rationale = models.TextField()
    evaluator = actor()
    evaluated = models.DateTimeField(auto_now_add=True)
    decision = models.CharField(max_length=16, blank=True)
    reason = models.TextField(blank=True)
    approver = actor(null=True)
    decided = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-id"]
