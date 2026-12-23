from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from accounts.security import client_address, throttled
from core.i18n import tr
from operations.services import audit, notify

from .business import record_interest, route
from .models import Inquiry, Interest, Page, Redirect, Taxon
from .paths import SECTIONS, path_for


class ContactForm(forms.ModelForm):
    consent = forms.BooleanField()

    class Meta:
        model = Inquiry
        fields = ["organization", "email", "message"]
        widgets = {"message": forms.Textarea}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["organization"].label = tr("Organization", "Organisation")
        self.fields["email"].label = tr("Contact email", "Adresse électronique")
        self.fields["message"].label = tr("Describe your project", "Décrivez votre projet")
        self.fields["consent"].label = tr(
            "I agree to APA Group using this information to respond to my inquiry.",
            "J’accepte qu’APA Group utilise ces informations pour répondre à ma demande.",
        )


def card(obj, lang):
    return {"label": obj.label(lang), "body": obj.body(lang), "url": obj.url(lang), "item": obj}


def listing(request, context, objects):
    pager = Paginator(objects, 12).get_page(request.GET.get("page"))
    context.update(pager=pager, items=[card(obj, request.lang) for obj in pager])


def meta(request, obj, section):
    lang = request.lang
    body = obj.body(lang)
    alt = obj.url("fr" if lang == "en" else "en")
    if request.GET:
        alt += "?" + request.GET.urlencode()
    return dict(
        section=section,
        obj=obj,
        title=obj.label(lang),
        body=body,
        alternate_url=alt,
        intro=getattr(obj, "intro_" + lang, ""),
        image_alt=getattr(obj, "alt_" + lang),
        description=getattr(obj, "seo_" + lang) or (body or obj.label(lang) + " · APA Group")[:160],
        canonical=settings.SITE_URL + obj.url(lang),
        canonical_en=settings.SITE_URL + obj.url("en"),
        canonical_fr=settings.SITE_URL + obj.url("fr"),
    )


def public_objects(section):
    if section in ("services", "industries"):
        qs = Taxon.objects.filter(active=True)
        return (
            qs.filter(kind="industry") if section == "industries" else qs.exclude(kind="industry")
        )
    return Page.objects.filter(active=True, kind=section, date__lte=timezone.localdate()).order_by(
        "position", "-date", "code"
    )


@require_http_methods(["GET", "HEAD", "POST"])
def public(request, segment="", slug=None):
    lang = request.lang
    section = next(
        (
            k
            for k in SECTIONS
            if path_for(k, lang) == (f"/{lang}/{segment}/" if segment else f"/{lang}/")
        ),
        None,
    )
    if not section:
        raise Http404
    root = get_object_or_404(Page, pk=section, kind="section", active=True)
    if section == "request" and not slug:
        code = request.GET.get("category")
        query = ""
        if code:
            selected = get_object_or_404(public_objects("services"), pk=code)
            query = "?" + urlencode({"category": selected.pk})
        destination = f"/{lang}/cases/new/" + query
        if not request.user.is_authenticated:
            return redirect(f"/{lang}/accounts/login/?" + urlencode({"next": destination}))
        return redirect(destination)
    if slug:
        if section not in ("services", "industries", "opportunities", "insights"):
            raise Http404
        found = public_objects(section).filter(**{f"slug_{lang}": slug}).first()
        if found is None:
            alias = get_object_or_404(Redirect, path=request.path)
            current = get_object_or_404(public_objects(section), pk=alias.code)
            return redirect(current.url(lang), permanent=True)
        root = found
    ctx = meta(request, root, section)
    ctx["detail"] = bool(slug)
    if section in ("home", "solutions"):
        ctx["featured_codes"] = set(
            Taxon.objects.filter(pk__in=("B", "A04"), active=True).values_list("pk", flat=True)
        )
    if section == "home":
        ctx["items"] = [
            card(obj, lang) for obj in public_objects("services").filter(kind="division")
        ]
        ctx["featured"] = [
            card(obj, lang) for k in ("opportunities", "insights") for obj in public_objects(k)[:2]
        ]
    elif section in ("contact", "partnerships"):
        form = ContactForm(request.POST if request.method == "POST" else None)
        if form.is_valid():
            if throttled(request, "inquiries", client_address(request), limit=5):
                form.add_error(
                    None,
                    tr("Please try again in ten minutes.", "Veuillez réessayer dans dix minutes."),
                )
            else:
                with transaction.atomic():
                    inquiry = form.save(commit=False)
                    inquiry.lang = lang
                    inquiry.kind = section

                    route(inquiry, request.membership)
                    inquiry.save()
                    audit(request.user, "inquiry_received", inquiry)
                    notify(
                        inquiry.owner,
                        "new",
                        inquiry,
                        "A new inquiry is assigned to you.",
                        "Une nouvelle demande vous est attribuée.",
                    )
                messages.success(
                    request,
                    tr(
                        "Thank you. We received your inquiry.",
                        "Merci. Nous avons reçu votre demande.",
                    ),
                )
                return redirect(root.url(lang))
        ctx["form"] = form
    elif section in ("services", "industries", "opportunities", "insights") and not slug:
        objects = public_objects(section)
        if section == "services":
            q = request.GET.get("q", "").strip()[:120]
            ctx["q"] = q
            objects = (
                objects.filter(
                    Q(**{f"name_{lang}__icontains": q}) | Q(**{f"body_{lang}__icontains": q})
                )
                if q
                else objects.filter(kind="division")
            )
        listing(request, ctx, objects)
    elif slug and section == "services":
        listing(request, ctx, root.children.filter(active=True))
        parent = root
        while parent.parent_id:
            parent = parent.parent
        ctx["related"] = [
            card(obj, lang)
            for obj in Taxon.objects.filter(services__in=[parent, root], active=True).distinct()
        ]
        if not ctx["body"]:
            ctx["body"] = parent.body(lang)
            ctx["description"] = (
                getattr(root, "seo_" + lang) or (ctx["title"] + " · " + ctx["body"])[:160]
            )
        if root.parent_id:
            ctx["parent"] = card(root.parent, lang)
    elif slug and section == "industries":
        listing(request, ctx, root.services.filter(active=True))
    elif slug and section == "opportunities":
        supplier = request.membership and request.membership.role == "supplier"
        ctx["closed"] = root.deadline is None or root.deadline <= timezone.now()
        if request.method == "POST":
            if not supplier:
                raise Http404
            with transaction.atomic():
                page = get_object_or_404(
                    public_objects(section).select_for_update(),
                    pk=root.pk,
                    deadline__gt=timezone.now(),
                )
                interest, created = Interest.objects.get_or_create(
                    page=page, organization=request.membership.organization
                )
                if created:
                    audit(request.user, "supplier_interest", interest)

                    record_interest(interest, lang)
            messages.success(request, tr("Interest recorded.", "Intérêt enregistré."))
            return redirect(root.url(lang))
        ctx["interested"] = (
            supplier
            and root.interests.filter(organization=request.membership.organization).exists()
        )
    return render(request, "sitepages/public.html", ctx)


@require_GET
def robots(request):
    body = "User-agent: *\n"
    for locale in ("en", "fr"):
        for segment in (
            "accounts",
            "portal",
            "files",
            "cases",
            "relations",
            "operations",
            "sourcing",
            "site-editor",
            "business",
        ):
            body += f"Disallow: /{locale}/{segment}/\n"
    for locale in ("en", "fr"):
        body += f"Sitemap: {settings.SITE_URL}/sitemap-{locale}.xml\n"
    return HttpResponse(body, content_type="text/plain")


@require_GET
def sitemap(request, locale):
    if locale not in ("en", "fr"):
        raise Http404
    entries = [
        *Page.objects.filter(kind="section", active=True).exclude(pk="request"),
        *Taxon.objects.filter(active=True),
        *public_objects("insights"),
        *public_objects("opportunities"),
    ]
    pages = [(obj.url(locale), obj.url("en"), obj.url("fr")) for obj in entries]
    return render(
        request,
        "sitepages/sitemap.xml",
        dict(site=settings.SITE_URL, pages=pages),
        content_type="application/xml",
    )
