import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .paths import path_for


class Named(models.Model):
    name_en = models.CharField(max_length=180)
    name_fr = models.CharField(max_length=180)

    def label(self, lang):
        return self.name_fr if lang == "fr" else self.name_en

    def __str__(self):
        from django.utils.translation import get_language

        return self.label(get_language())

    class Meta:
        abstract = True


class Country(Named):
    code = models.CharField(max_length=2, primary_key=True)
    is_african = models.BooleanField(default=False)


class Place(Named):
    country = models.ForeignKey(Country, on_delete=models.PROTECT)
    kind = models.CharField(max_length=80)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)

    def clean(self):
        ancestor = self.parent
        while ancestor:
            if ancestor.pk == self.pk or ancestor.country_id != self.country_id:
                raise ValidationError("Invalid place hierarchy / Hiérarchie géographique invalide")
            ancestor = ancestor.parent


class Image(models.Model):
    """Re-encoded public illustrations. Draft media has no public endpoint."""

    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    webp = models.BinaryField()


class Published(Named):
    position = models.IntegerField(default=0)
    seo_en = models.CharField(max_length=160, blank=True)
    seo_fr = models.CharField(max_length=160, blank=True)
    image = models.ForeignKey(Image, on_delete=models.PROTECT, null=True, blank=True)
    alt_en = models.CharField(max_length=200, blank=True)
    alt_fr = models.CharField(max_length=200, blank=True)
    code = models.SlugField(max_length=60, primary_key=True)
    active = models.BooleanField(default=False, db_index=True)
    slug_en = models.SlugField(max_length=190, blank=True)
    slug_fr = models.SlugField(max_length=190, blank=True)
    body_en = models.TextField(blank=True)
    body_fr = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["position", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["slug_" + lang],
                condition=~models.Q(**{"slug_" + lang: ""}),
                name="unique_%(class)s_slug_" + lang,
            )
            for lang in ("en", "fr")
        ]

    def body(self, lang):
        return self.body_fr if lang == "fr" else self.body_en

    def slug(self, lang):
        return self.slug_fr if lang == "fr" else self.slug_en


class Taxon(Published):
    kind = models.CharField(max_length=25, db_index=True)
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="children"
    )
    industries = models.ManyToManyField(
        "self", symmetrical=False, blank=True, related_name="services"
    )

    def url(self, lang):
        return (
            path_for("industries" if self.kind == "industry" else "services", lang)
            + self.slug(lang)
            + "/"
        )

    def clean(self):
        if self.kind in ("division", "industry"):
            if self.parent_id:
                raise ValidationError("Root item / Rubrique principale")
        elif not self.parent_id:
            raise ValidationError("Parent required / Parent requis")
        ancestor = self.parent
        while ancestor:
            if ancestor.pk == self.pk or ancestor.kind == "industry" or not ancestor.active:
                raise ValidationError("Invalid parent / Parent invalide")
            ancestor = ancestor.parent


class Page(Published):
    menu = models.BooleanField(default=False)
    footer = models.BooleanField(default=False)
    intro_en = models.CharField(max_length=500, blank=True)
    intro_fr = models.CharField(max_length=500, blank=True)
    kind = models.CharField(max_length=25, db_index=True)
    attribution = models.CharField(max_length=250, blank=True)
    source = models.URLField(blank=True)
    date = models.DateField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)

    def url(self, lang):
        if self.kind == "section":
            return path_for(self.code, lang)
        return path_for(self.kind, lang) + self.slug(lang) + "/"


class Revision(models.Model):
    target = models.CharField(max_length=20)
    code = models.CharField(max_length=60)
    version = models.PositiveIntegerField()
    payload = models.JSONField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=20, default="draft")


class Interest(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.PROTECT)
    page = models.ForeignKey(Page, on_delete=models.PROTECT, related_name="interests")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "page"], name="unique_interest")
        ]


class Inquiry(models.Model):
    history = models.JSONField(default=list, blank=True)
    kind = models.CharField(max_length=20)
    organization = models.CharField(max_length=150)
    email = models.EmailField()
    message = models.TextField(max_length=3000)
    lang = models.CharField(max_length=2)
    created_at = models.DateTimeField(auto_now_add=True)
    consent_version = models.CharField(max_length=20, default="inquiry-v1")
    status = models.CharField(max_length=12, default="new", db_index=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    owner_grant = models.ForeignKey("accounts.Membership", null=True, on_delete=models.PROTECT)
    interest = models.OneToOneField("Interest", null=True, on_delete=models.PROTECT)
    next_action = models.CharField(max_length=250, blank=True)
    due_date = models.DateField(null=True, blank=True)
    outcome = models.CharField(max_length=500, blank=True)
    version = models.PositiveIntegerField(default=0)


class Redirect(models.Model):
    """Reserve every published localized path for its original stable ID."""

    path = models.CharField(max_length=250, unique=True)
    code = models.CharField(max_length=60)
