import uuid

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.urls import reverse


class Documents(models.Manager):
    def for_object(self, parent):
        return self.filter(
            content_type=ContentType.objects.get_for_model(parent), object_id=str(parent.pk)
        ).defer("data")


class Document(models.Model):
    """Immutable private payload, in the same backup and transaction as its parent."""

    objects = Documents()
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    content_type = models.ForeignKey(ContentType, on_delete=models.PROTECT)
    object_id = models.CharField(max_length=128)
    parent = GenericForeignKey()
    classification = models.CharField(max_length=80)
    original_name = models.CharField(max_length=255)
    version = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    digest = models.CharField(max_length=64)
    data = models.BinaryField()
    status = models.CharField(max_length=16, default="quarantined")

    def download_url(self, lang):
        return reverse("download", kwargs={"lang": lang, "key": self.key})

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["content_type", "object_id", "classification", "version"],
                name="file_version",
            )
        ]
        ordering = ["-id"]
