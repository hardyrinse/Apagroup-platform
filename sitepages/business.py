"""Private follow-up queue. Leads and expressions of interest confer no quotation rights."""

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.models import Membership
from core.i18n import tr
from operations.services import audit, notify

from .models import Inquiry


def grants():
    return Membership.objects.filter(
        role="business", active=True, user__is_active=True, organization__kind="staff"
    ).select_related("user")


def current(request):
    if not request.membership or request.membership.role != "business":
        raise Http404
    return get_object_or_404(grants(), pk=request.membership.pk, user=request.user)


def assign(item, member):
    item.owner_grant = member
    item.owner = member.user if member else None


def route(item, member=None):
    if member and member.role == "client" and item.kind == "contact":
        item.kind = "client"
    assign(item, grants().order_by("pk").first())


def record_interest(interest, lang):
    # Keep only the public listing title and the submitting organization's name.
    # Neither supplier records nor an individual user's email are exposed to this role.
    item = Inquiry(
        kind="interest",
        interest=interest,
        lang=lang,
        organization=interest.organization.name,
        message=interest.page.label(lang),
        consent_version="interest-v1",
    )
    route(item)
    item.save()
    audit(None, "interest_received", item)
    notify(
        item.owner,
        "new",
        item,
        "A supplier expressed interest.",
        "Un fournisseur a manifesté son intérêt.",
    )


def kinds():
    return {
        "contact": tr("Contact", "Contact"),
        "client": tr("Client inquiry", "Demande client"),
        "partnerships": tr("Partnership", "Partenariat"),
        "interest": tr("Supplier interest", "Intérêt fournisseur"),
        "commercial": tr("Commercial opportunity", "Opportunité commerciale"),
    }


def stages():
    return {
        "new": tr("New", "Nouveau"),
        "active": tr("Follow-up", "Suivi en cours"),
        "opportunity": tr("Commercial opportunity", "Opportunité commerciale"),
        "closed": tr("Closed", "Clôturé"),
    }


class StaffChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.user.get_full_name() or obj.user.email or obj.user.username


class FollowUp(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    owner_grant = StaffChoice(queryset=Membership.objects.none(), empty_label=None)
    status = forms.ChoiceField()
    next_action = forms.CharField(required=False, max_length=250)
    due_date = forms.DateField(
        required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    outcome = forms.CharField(widget=forms.Textarea, required=False, max_length=500)

    def __init__(self, member, item, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = member
        self.initial = {name: getattr(item, name) for name in self.fields if name != "owner_grant"}
        self.initial["owner_grant"] = member.pk
        self.initial["outcome"] = ""
        self.initial["status"] = "active" if item.status == "new" else item.status
        self.fields["owner_grant"].queryset = (
            grants().filter(organization=member.organization).order_by("user__username")
        )
        self.fields["status"].choices = [(k, v) for k, v in stages().items() if k != "new"]
        self.fields["owner_grant"].label = tr("Owner", "Responsable")
        self.fields["status"].label = tr("Stage", "Étape")
        self.fields["next_action"].label = tr("Next action", "Prochaine action")
        self.fields["due_date"].label = tr("Due date", "Échéance")
        self.fields["outcome"].label = tr("Update or final outcome", "Suivi ou résultat final")

    def clean(self):
        values = super().clean()
        required = ["outcome"] if values.get("status") == "closed" else ["next_action", "due_date"]
        for field in required:
            if field in values and not values[field]:
                self.add_error(field, tr("Required for this stage.", "Obligatoire à cette étape."))
        if values.get("status") == "closed" and values.get("owner_grant") != self.owner:
            self.add_error(
                "owner_grant",
                tr(
                    "Only the current owner can close this inquiry.",
                    "Seul le responsable actuel peut clôturer cette demande.",
                ),
            )
        return values


class Lead(forms.ModelForm):
    consent = forms.BooleanField()

    class Meta:
        model = Inquiry
        fields = ["organization", "email", "message"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["organization"].label = tr("Organization", "Organisation")
        self.fields["email"].label = tr("Contact email", "Adresse électronique")
        self.fields["message"].label = tr("Scope of opportunity", "Objet de l’opportunité")
        self.fields["consent"].label = tr(
            "I have permission to record this contact for follow-up.",
            "J’ai l’autorisation d’enregistrer ce contact pour le suivi.",
        )


def available(member):
    # Unassigned public intakes can be claimed by the intake team. Return only a count
    # before an audited claim. Reassigned records must stay in the same staff team.
    orphan = Q(owner_grant__isnull=True, owner__isnull=True)
    revoked = Q(owner_grant__organization=member.organization) & ~Q(owner_grant__in=grants())
    return Inquiry.objects.filter(orphan | revoked).exclude(status="closed")


def assigned(member):
    return Inquiry.objects.filter(owner_grant=member, owner=member.user)


@require_GET
def queue(request):
    member = current(request)
    items = assigned(member).defer("history", "outcome")
    today = timezone.localdate()
    filters = {**stages(), "overdue": tr("Overdue", "En retard")}
    status = request.GET.get("status", "")
    kind = request.GET.get("kind", "")
    if status == "overdue":
        items = items.exclude(status="closed").filter(due_date__lt=today)
    elif status in filters:
        items = items.filter(status=status)
    if kind in kinds():
        items = items.filter(kind=kind)
    pages = Paginator(items.order_by("due_date", "-created_at", "pk"), 20).get_page(
        request.GET.get("page")
    )
    for row in pages:
        row.source = kinds().get(row.kind)
        row.stage = stages().get(row.status)
        row.overdue = row.due_date and row.due_date < today and row.status != "closed"
    return render(
        request,
        "sitepages/business.html",
        dict(
            pages=pages,
            backlog=available(member).count(),
            filters=filters,
            status=status,
            kinds=kinds(),
            kind=kind,
        ),
    )


@require_POST
@transaction.atomic
def claim(request):
    member = current(request)
    # Restrict the lock to the chosen inquiry, not nullable membership joins.
    item = (
        available(member)
        .select_for_update(of=("self",), skip_locked=True)
        .order_by("created_at", "pk")
        .first()
    )
    if not item:
        messages.info(request, tr("No inquiries available.", "Aucune demande disponible."))
        return redirect("business", request.lang)
    assign(item, member)
    item.version += 1
    item.save()
    audit(request.user, "inquiry_claimed", item)
    return redirect("business_detail", request.lang, item.pk)


@require_http_methods(["GET", "POST"])
@transaction.atomic
def create(request):
    member = current(request)
    form = Lead(request.POST if request.method == "POST" else None)
    if form.is_valid():
        item = form.save(commit=False)
        assign(item, member)
        item.kind = "commercial"
        item.lang = request.lang
        item.consent_version = "staff-intake-v1"
        item.save()
        audit(request.user, "lead_created", item)
        return redirect("business_detail", request.lang, item.pk)
    return render(request, "sitepages/business_detail.html", {"form": form})


@require_http_methods(["GET", "POST"])
@transaction.atomic
def detail(request, pk):
    member = current(request)
    qs = assigned(member)
    saving = request.method == "POST"
    item = get_object_or_404(qs.select_for_update() if saving else qs, pk=pk)
    form = FollowUp(member, item, request.POST if saving else None)
    status = 200
    if saving and item.status == "closed":
        raise Http404
    if form.is_valid():
        values = form.cleaned_data
        if values["version"] != item.version:
            status = 409
            form.add_error(
                None,
                tr(
                    "This record changed. Reload before saving.",
                    "Ce dossier a changé. Actualisez la page avant d’enregistrer.",
                ),
            )
        else:
            new_owner = values["owner_grant"]
            assign(item, new_owner)
            previous = item.status
            item.status = values["status"]
            item.next_action = values["next_action"] if item.status != "closed" else ""
            item.due_date = values["due_date"] if item.status != "closed" else None
            item.outcome = values["outcome"]
            item.version += 1
            item.history.append(
                {
                    "at": timezone.now().isoformat(timespec="minutes"),
                    "actor": member.pk,
                    "owner": new_owner.pk,
                    "status": item.status,
                    "next_action": item.next_action,
                    "outcome": item.outcome,
                    "due": item.due_date.isoformat() if item.due_date else "",
                }
            )
            item.save()
            audit(request.user, "inquiry_updated", item, f"{previous} → {item.status}")
            messages.success(request, tr("Follow-up recorded.", "Suivi enregistré."))
            if new_owner != member:
                notify(
                    item.owner,
                    f"assigned:{item.version}",
                    item,
                    "A new inquiry is assigned to you.",
                    "Une nouvelle demande vous est attribuée.",
                )
                return redirect("business", request.lang)
            return redirect("business_detail", request.lang, item.pk)
    history = [
        {**entry, "stage": stages().get(entry["status"])} for entry in reversed(item.history)
    ]
    return render(
        request,
        "sitepages/business_detail.html",
        {
            "item": item,
            "source": kinds().get(item.kind),
            "stage": stages().get(item.status),
            "history": history,
            "form": form,
        },
        status=status,
    )


urlpatterns = [
    path("", queue, name="business"),
    path("claim/", claim, name="business_claim"),
    path("new/", create, name="business_new"),
    path("<int:pk>/", detail, name="business_detail"),
]
