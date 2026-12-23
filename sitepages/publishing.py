"""Bilingual editorial workflow. Only reviewed snapshots can change public rows."""

from io import BytesIO
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods, require_safe
from PIL import Image as Raster
from PIL import ImageOps

from core.i18n import tr
from operations.services import audit

from .models import Image, Page, Redirect, Revision, Taxon

KINDS = {
    "insights": ("Article", "Article"),
    "opportunities": ("Opportunity", "Opportunité"),
    "division": ("Division", "Division"),
    "industry": ("Industry", "Secteur"),
    "category": ("Category", "Catégorie"),
    "subcategory": ("Subcategory", "Sous-catégorie"),
    "product": ("Product", "Produit"),
    "equipment": ("Equipment type", "Type de matériel"),
    "professional": ("Professional service", "Service professionnel"),
    "classification": ("Classification", "Classification"),
}
MODELS = {"page": Page, "taxon": Taxon}
STATUSES = {
    "draft": ("Draft", "Brouillon"),
    "submitted": ("Awaiting review", "À relire"),
    "published": ("Published", "Publié"),
    "withdrawn": ("Withdrawn", "Retiré"),
    "returned": ("Returned", "Renvoyé"),
    "superseded": ("Replaced", "Remplacé"),
}


def editor(request):
    member = request.membership
    if not member or member.role != "editor" or member.organization.kind != "staff":
        raise Http404


def normalized_image(upload):
    invalid = ValidationError(
        tr(
            "Use JPEG or PNG up to 5 MB and 16 megapixels.",
            "Utilisez un fichier JPEG ou PNG de 5 Mo et 16 mégapixels maximum.",
        )
    )
    if upload.size > 5 * 1024 * 1024:
        raise invalid
    try:
        with Raster.open(upload, formats=["JPEG", "PNG"]) as source:
            if (
                source.width * source.height > 16_000_000
                or upload.content_type != Raster.MIME[source.format]
            ):
                raise invalid
            result = ImageOps.exif_transpose(source).convert("RGB")
            result.thumbnail((1600, 1200))
            output = BytesIO()
            result.save(output, format="WEBP", quality=82)
            return output.getvalue()
    except (OSError, ValueError, Raster.DecompressionBombError, SyntaxError):
        raise invalid from None


class Change(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def __init__(self, *args, obj, **kwargs):
        self.obj = obj
        super().__init__(*args, **kwargs)
        self.fields["position"] = forms.IntegerField(
            required=False,
            min_value=-10000,
            max_value=10000,
            label=tr("Display order (lowest first)", "Ordre d’affichage (croissant)"),
        )
        for locale in ("en", "fr"):
            suffix = f" ({locale.upper()})"
            self.fields["name_" + locale] = forms.CharField(
                label=tr("Title", "Titre") + suffix, max_length=180
            )
            if obj.kind != "section":
                self.fields["slug_" + locale] = forms.SlugField(
                    label=tr("URL segment", "Segment d’adresse") + suffix,
                    max_length=190,
                    required=False,
                )
            self.fields["body_" + locale] = forms.CharField(
                label=tr("Content", "Contenu") + suffix,
                widget=forms.Textarea(attrs={"rows": 4}),
                required=isinstance(obj, Page),
                max_length=30000,
            )
            self.fields["seo_" + locale] = forms.CharField(
                label=tr("Search description", "Description SEO") + suffix,
                max_length=160,
                required=False,
            )
            if isinstance(obj, Page) and obj.pk == "home":
                self.fields["intro_" + locale] = forms.CharField(
                    label=tr("Introduction", "Introduction") + suffix,
                    max_length=500,
                    required=False,
                )
            self.fields["alt_" + locale] = forms.CharField(
                label=tr("Image description", "Description de l’image") + suffix,
                max_length=200,
                required=False,
            )
        self.fields["picture"] = forms.FileField(
            label=tr("Approved image · JPEG or PNG", "Image autorisée · JPEG ou PNG"),
            required=False,
        )
        if obj.image_id:
            self.fields["remove"] = forms.BooleanField(
                label=tr("Remove image", "Retirer l’image"), required=False
            )
        if isinstance(obj, Taxon):
            if obj.kind not in ("industry", "division"):
                self.fields["parent"] = forms.ModelChoiceField(
                    label=tr("Parent", "Rubrique parente"),
                    queryset=Taxon.objects.filter(active=True)
                    .exclude(kind="industry")
                    .exclude(pk=obj.pk),
                )
            if obj.kind != "industry":
                self.fields["industries"] = forms.ModelMultipleChoiceField(
                    label=tr("Linked industries", "Secteurs associés"),
                    queryset=Taxon.objects.filter(kind="industry", active=True),
                    required=False,
                )
        else:
            if obj.kind != "section":
                self.fields["attribution"] = forms.CharField(
                    label=tr("Author", "Auteur"), max_length=250
                )
                self.fields["source"] = forms.URLField(
                    label=tr("Source URL", "Adresse de la source"),
                    required=obj.kind == "insights",
                    max_length=200,
                    assume_scheme="https",
                )
                self.fields["date"] = forms.DateField(
                    label=tr("Publication date", "Date de publication"),
                    widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
                )
                if obj.kind == "opportunities":
                    self.fields["deadline"] = forms.DateTimeField(
                        label=tr("Deadline (UTC)", "Échéance (UTC)"),
                        widget=forms.DateTimeInput(
                            format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}
                        ),
                    )
            self.fields["menu"] = forms.BooleanField(
                label=tr("Feature in resources menu", "Ajouter au menu Ressources"), required=False
            )
            self.fields["footer"] = forms.BooleanField(
                label=tr("Feature in footer", "Ajouter au pied de page"), required=False
            )
        if obj.kind != "section":
            self.fields["active"] = forms.BooleanField(
                label=tr("Active after review", "Actif après relecture"), required=False
            )

    def clean_picture(self):
        upload = self.cleaned_data.get("picture")
        return normalized_image(upload) if upload else None

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        if self.obj.image_id and not data.get("remove") or data.get("picture"):
            if not (data["alt_en"] and data["alt_fr"]):
                raise ValidationError(
                    tr(
                        "Describe the image in both languages.",
                        "Décrivez l’image dans les deux langues.",
                    )
                )
        if self.obj.kind != "section":
            for lang in ("en", "fr"):
                key = "slug_" + lang
                data[key] = data[key] or slugify(data["name_" + lang])
                if not data[key] or len(data[key]) > 190:
                    self.add_error(
                        key,
                        tr("Enter a valid URL segment.", "Saisissez un segment d’adresse valide."),
                    )
        if data.get("source") and not data["source"].startswith("https://"):
            self.add_error("source", tr("Use HTTPS.", "Utilisez HTTPS."))
        if data.get("deadline") and data["deadline"].date() < data["date"]:
            self.add_error(
                "deadline",
                tr("Deadline precedes publication.", "Échéance antérieure à la publication."),
            )
        return data

    def snapshot(self, user):
        data = self.cleaned_data.copy()
        data.pop("version")
        image_id = self.obj.image_id
        picture = data.pop("picture")
        if data.pop("remove", False):
            image_id = None
        if picture:
            image_id = Image.objects.create(uploaded_by=user, webp=picture).pk
        for key in ("deadline", "date"):
            if key in data:
                data[key] = data[key].isoformat()
        if "parent" in data:
            data["parent_id"] = data.pop("parent").pk
        if "industries" in data:
            data["industries"] = list(data["industries"].values_list("pk", flat=True))
        data["position"] = data["position"] or 0
        data.setdefault("active", True)
        return dict(data, kind=self.obj.kind, image_id=image_id)


def preview(rev, current=None):
    fields = {key: value for key, value in rev.payload.items() if key != "industries"}
    obj = current or MODELS[rev.target](code=rev.code, version=rev.version)
    for key, value in fields.items():
        setattr(obj, key, value)
    # Keep dates native for form widgets and localized previews.
    for key in ("date", "deadline"):
        if key in fields:
            setattr(obj, key, obj._meta.get_field(key).to_python(fields[key]))
    return obj


def check_paths(obj):
    if obj.kind == "section":
        return
    scope = type(obj).objects.exclude(pk=obj.pk)
    for lang in ("en", "fr"):
        taken = scope.filter(**{f"slug_{lang}": obj.slug(lang)}).exists()
        if taken or Redirect.objects.filter(path=obj.url(lang)).exclude(code=obj.pk).exists():
            raise ValidationError(
                tr("This URL is already reserved.", "Cette adresse est déjà réservée.")
            )


@transaction.atomic
def release(rev, reviewer):
    # Serialize publications including new slugs and cross-record moves.
    Page.objects.select_for_update().get(pk="home")
    current = MODELS[rev.target].objects.filter(pk=rev.code).first()
    if (current.version if current else 0) != rev.version:
        raise ValidationError(
            tr(
                "A newer version exists. Start from the current edition.",
                "Une nouvelle version existe. Partez de la version actuelle.",
            )
        )
    old_paths = (
        [current.url(lang) for lang in ("en", "fr")]
        if current and current.kind != "section"
        else []
    )
    obj = preview(rev, current)
    check_paths(obj)
    obj.full_clean()
    if isinstance(obj, Taxon):
        if not obj.active and Taxon.objects.filter(parent_id=obj.pk, active=True).exists():
            raise ValidationError(
                tr(
                    "Move or retire active children first.",
                    "Déplacez ou retirez les rubriques actives au préalable.",
                )
            )
        linked = rev.payload.get("industries", [])
        if Taxon.objects.filter(pk__in=linked, kind="industry", active=True).count() != len(linked):
            raise ValidationError(tr("Check linked industries.", "Vérifiez les secteurs associés."))
    for path in old_paths:
        Redirect.objects.get_or_create(path=path, defaults={"code": obj.pk})
    obj.version += 1
    obj.save()
    if isinstance(obj, Taxon):
        obj.industries.set(linked)
    rev.status = "published" if obj.active else "withdrawn"
    rev.reviewer = reviewer
    rev.reviewed_at = timezone.now()
    rev.save()
    audit(reviewer, "content_" + rev.status, rev)


@require_safe
def catalogue(request):
    editor(request)
    section = request.GET.get("section", "page")
    q = request.GET.get("q", "")[:120].strip()
    if section == "revisions":
        rows = (
            Revision.objects.select_related("author", "reviewer")
            .filter(Q(code__icontains=q) | Q(status__icontains=q))
            .order_by("-id")
        )
    elif section in MODELS:
        rows = MODELS[section].objects.filter(
            Q(pk__icontains=q) | Q(name_en__icontains=q) | Q(name_fr__icontains=q)
        )
    else:
        raise Http404
    page = Paginator(rows, 24).get_page(request.GET.get("page"))
    if section == "revisions":
        for row in page:
            row.stage = tr(*STATUSES[row.status])
    return render(
        request,
        "sitepages/catalogue.html",
        {
            "pager": page,
            "section": section,
            "q": q,
            "kinds": [(key, tr(*label)) for key, label in KINDS.items()],
        },
    )


@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, kind=None, target=None, code=None, pk=None):
    editor(request)
    revision = None
    if pk:
        revision = get_object_or_404(
            Revision.objects.select_for_update(),
            pk=pk,
            author=request.user,
            status__in=("draft", "returned"),
        )
        obj = preview(revision)
        target = revision.target
        linked = revision.payload.get("industries", [])
    elif kind in KINDS:
        target = "page" if kind in ("insights", "opportunities") else "taxon"
        obj = MODELS[target](kind=kind, active=True, code=uuid4().hex)
        linked = []
    elif target in MODELS:
        obj = get_object_or_404(MODELS[target], pk=code)
        linked = (
            list(obj.industries.filter(active=True).values_list("pk", flat=True))
            if target == "taxon"
            else []
        )
    else:
        raise Http404
    initial = {**vars(obj), "parent": getattr(obj, "parent_id", None), "industries": linked}
    form = Change(
        request.POST if request.method == "POST" else None,
        request.FILES or None,
        obj=obj,
        initial=initial,
    )
    if form.is_valid():
        if form.cleaned_data["version"] != obj.version:
            form.add_error(
                None, tr("Reload the current edition.", "Rechargez la version actuelle.")
            )
        else:
            rev = Revision.objects.create(
                target=target,
                code=obj.pk,
                author=request.user,
                version=obj.version,
                payload=form.snapshot(request.user),
            )
            if revision:
                revision.status = "superseded"
                revision.save()
            audit(request.user, "content_draft", rev)
            return redirect("edition", request.lang, rev.pk)
    return render(request, "sitepages/edit.html", {"obj": obj, "form": form})


@require_http_methods(["GET", "POST"])
@transaction.atomic
def edition(request, pk):
    editor(request)
    rev = get_object_or_404(Revision.objects.select_for_update(), pk=pk)
    author = rev.author_id == request.user.pk
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "submit" and author and rev.status == "draft":
            rev.status = "submitted"
        elif not author and rev.status == "submitted" and action in ("return", "release"):
            if action == "release":
                if not all(request.POST.get(k) == "on" for k in ("reviewed_en", "reviewed_fr")):
                    messages.error(
                        request, tr("Confirm both translations.", "Confirmez les deux traductions.")
                    )
                    return redirect("edition", request.lang, rev.pk)
                try:
                    release(rev, request.user)
                except ValidationError as exc:
                    messages.error(request, " ".join(exc.messages))
                return redirect("edition", request.lang, rev.pk)
            rev.status = "returned"
            rev.reviewer = request.user
            rev.reviewed_at = timezone.now()
        else:
            raise Http404
        rev.save()
        audit(request.user, "content_" + rev.status, rev)
        return redirect("edition", request.lang, rev.pk)
    return render(
        request,
        "sitepages/edition.html",
        {
            "rev": rev,
            "author": author,
            "stage": tr(*STATUSES[rev.status]),
            "obj": preview(rev),
            "linked": Taxon.objects.filter(pk__in=rev.payload.get("industries", [])),
        },
    )


@require_safe
def illustration(request, key, private=False):
    if private:
        editor(request)
    elif not (
        Taxon.objects.filter(image__key=key, active=True).exists()
        or Page.objects.filter(
            Q(kind="section") | Q(date__lte=timezone.localdate()), image__key=key, active=True
        ).exists()
    ):
        raise Http404
    image = get_object_or_404(Image, key=key)
    return HttpResponse(bytes(image.webp), content_type="image/webp")
