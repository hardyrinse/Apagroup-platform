"""Redacted audit index, delivery ledger and safe scheduling controls."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=120, db_index=True)
    resource = models.CharField(max_length=100)
    object_id = models.CharField(max_length=128)
    reason = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at", "-id"]


class Policy(models.Model):
    """Singleton configured by system administrators. No credentials or routing addresses."""

    version = models.PositiveIntegerField(default=1)
    mail = models.BooleanField(default=True)
    scan_requested_by = models.ForeignKey(
        "accounts.Membership", null=True, on_delete=models.PROTECT
    )
    scan_through = models.PositiveBigIntegerField(default=0)
    scan_cursor = models.PositiveBigIntegerField(default=0)
    lead_hours = models.PositiveSmallIntegerField(default=24)
    daily_summary = models.BooleanField(default=False)
    reminder_en = models.CharField(
        max_length=180, default="A quotation deadline is approaching. Check your invitations."
    )
    reminder_fr = models.CharField(
        max_length=180, default="Une échéance approche. Consultez vos invitations."
    )


class Delivery(models.Model):
    """An app-channel delivery *is* the inbox entry. Never attach source content."""

    membership = models.ForeignKey("accounts.Membership", on_delete=models.PROTECT)
    role = models.CharField(max_length=40)
    channel = models.CharField(max_length=5, choices=[("app", "app"), ("email", "email")])
    event = models.CharField(max_length=180)
    resource = models.CharField(max_length=100)
    object_id = models.CharField(max_length=128)
    version = models.PositiveIntegerField(default=1)
    en = models.TextField()
    fr = models.TextField()
    state = models.CharField(max_length=12, default="pending")
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    due = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True)
    locale = models.CharField(max_length=2, blank=True)
    read = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "membership",
                    "role",
                    "channel",
                    "event",
                    "resource",
                    "object_id",
                    "version",
                ],
                name="unique_delivery",
            )
        ]
        indexes = [
            models.Index(fields=["state", "due"]),
            models.Index(fields=["membership", "channel", "state", "-sent_at"]),
        ]


class DailySummary(models.Model):
    """Previous UTC day's activity, retained without identities, references or prices."""

    team = models.ForeignKey("accounts.Organization", on_delete=models.PROTECT)
    day = models.DateField()
    generated_at = models.DateTimeField(auto_now_add=True)
    requests = models.PositiveIntegerField()
    consultations = models.PositiveIntegerField()
    received = models.PositiveIntegerField()
    completed = models.PositiveIntegerField()

    class Meta:
        ordering = ["-day"]
        constraints = [
            models.UniqueConstraint(fields=["team", "day"], name="daily_activity_per_team")
        ]
