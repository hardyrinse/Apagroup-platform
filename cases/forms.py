from decimal import Decimal

import pycountry
from django import forms
from django.utils import timezone
from django.utils.translation import get_language

from accounts.models import Membership
from core.i18n import tr
from sitepages.models import Country, Place, Taxon

from .labels import KINDS, label
from .models import Case, Item, Workflow


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self):
        super().__init__(format="%Y-%m-%d")


class LocalizedChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.label(get_language())


class PlaceChoice(LocalizedChoice):
    def label_from_instance(self, obj):
        parts = [obj.label(get_language())]
        if obj.parent_id:
            parts.insert(0, obj.parent.label(get_language()))
        return obj.country_id + " · " + " / ".join(parts)


class Draft(forms.ModelForm):
    place = PlaceChoice(
        queryset=Place.objects.select_related("parent").order_by("country_id", "pk"), required=False
    )
    category = LocalizedChoice(queryset=Taxon.objects.filter(active=True), required=False)
    country = LocalizedChoice(queryset=Country.objects.all(), required=False)
    upload = forms.FileField(required=False)
    currency = forms.ChoiceField(
        choices=[("", "—")]
        + [(c.alpha_3, c.alpha_3) for c in sorted(pycountry.currencies, key=lambda c: c.alpha_3)],
        required=False,
    )

    class Meta:
        model = Case
        fields = (
            "category",
            "description",
            "quantity",
            "unit",
            "country",
            "place",
            "destination",
            "due_date",
            "budget",
            "currency",
        )
        widgets = {"due_date": DateInput(), "description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "category": ("Service or category", "Service ou catégorie"),
            "description": ("What do you need?", "Quel est votre besoin ?"),
            "quantity": ("Quantity", "Quantité"),
            "unit": ("Unit", "Unité"),
            "country": ("Delivery country", "Pays de livraison"),
            "place": ("Administrative area (optional)", "Zone administrative (facultatif)"),
            "destination": ("City, region or delivery site", "Ville, région ou lieu de livraison"),
            "due_date": ("Required by", "Date souhaitée"),
            "budget": ("Estimated budget (optional)", "Budget prévisionnel (facultatif)"),
            "currency": ("Currency", "Devise"),
            "upload": ("Specification (optional)", "Cahier des charges (facultatif)"),
        }
        for key, pair in labels.items():
            self.fields[key].label = label(pair)
        for key in ("country", "category"):
            self.fields[key].queryset = self.fields[key].queryset.order_by("name_" + get_language())

    def clean(self):
        data = super().clean()
        if data.get("place") and data["place"].country != data.get("country"):
            self.add_error(
                "place",
                tr(
                    "Choose an area within the delivery country.",
                    "Choisissez une zone située dans le pays de livraison.",
                ),
            )
        if data.get("budget") is not None:
            if data["budget"] < 0:
                self.add_error(
                    "budget",
                    tr("Enter a non-negative amount.", "Saisissez un montant positif ou nul."),
                )
            if not data.get("currency"):
                self.add_error(
                    "currency",
                    tr(
                        "Select the currency for your estimated budget.",
                        "Sélectionnez la devise du budget prévisionnel.",
                    ),
                )
        if data.get("quantity") is not None and data["quantity"] <= 0:
            self.add_error(
                "quantity", tr("Quantity must be positive.", "La quantité doit être positive.")
            )
        return data


class Line(forms.ModelForm):
    quantity = forms.DecimalField(min_value=Decimal("0.001"), max_digits=14, decimal_places=3)

    class Meta:
        model = Item
        fields = ("description", "quantity", "unit")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["description"].label = tr("Additional item", "Article complémentaire")
        self.fields["quantity"].label = tr("Quantity", "Quantité")
        self.fields["unit"].label = tr("Unit", "Unité")


class Assignment(forms.Form):
    assignment_country = LocalizedChoice(queryset=Country.objects.all(), required=False)
    kind = forms.ChoiceField()
    officer = forms.ModelChoiceField(queryset=Membership.objects.none())
    evaluator = forms.ModelChoiceField(queryset=Membership.objects.none(), required=False)
    approver = forms.ModelChoiceField(queryset=Membership.objects.none(), required=False)

    def __init__(self, member, case, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [(k, label(v)) for k, v in KINDS.items()]
        self.fields["kind"].label = tr("Assignment type", "Type de mission")
        field = self.fields["assignment_country"]
        field.queryset = Country.objects.order_by("name_" + get_language())
        field.label = tr("Assignment country", "Pays de la mission")
        field.initial = case.country_id
        for role, pair in {
            "officer": ("Officer", "Responsable"),
            "evaluator": ("Evaluator", "Évaluateur"),
            "approver": ("Internal approver", "Approbateur interne"),
        }.items():
            field = self.fields[role]
            field.label = label(pair)
            field.queryset = (
                Membership.objects.filter(
                    organization=member.organization, active=True, role=role, user__is_active=True
                )
                .exclude(user__memberships__organization=case.organization)
                .select_related("user")
            )
            field.label_from_instance = lambda m: m.user.get_full_name() or m.user.email
        self.fields["officer"].initial = member.pk

    def clean(self):
        data = super().clean()
        if data.get("kind") == "sourcing":
            if (
                len({data[k].user_id for k in ("officer", "evaluator", "approver") if data.get(k)})
                != 3
            ):
                raise forms.ValidationError(
                    tr(
                        "Select three distinct staff members for sourcing.",
                        "Désignez trois agents distincts pour la consultation.",
                    )
                )
        else:
            data["evaluator"] = data["approver"] = None
        return data


class Rules(forms.ModelForm):
    kind = forms.ChoiceField()

    class Meta:
        model = Workflow
        fields = ("kind", "require_plan", "require_instruction", "require_feedback")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [(k, label(v)) for k, v in KINDS.items()]
        self.fields["kind"].label = tr("Assignment type", "Type de mission")
        self.fields["require_plan"].label = tr(
            "Require a planned milestone before completion",
            "Exiger un jalon prévu avant achèvement",
        )
        self.fields["require_instruction"].label = tr(
            "Require an instruction record even for advisory work",
            "Exiger une instruction même pour une mission de conseil",
        )
        self.fields["require_feedback"].label = tr(
            "Require client feedback before closure", "Exiger un avis du client avant clôture"
        )


class Action(forms.Form):
    text = forms.CharField(max_length=6000, required=False)
    date = forms.DateField(required=False, input_formats=["%Y-%m-%d"])
    release = forms.BooleanField(required=False)

    def clean_date(self):
        value = self.cleaned_data.get("date")
        if value and value > timezone.localdate() and self.data.get("action") == "delivery":
            raise forms.ValidationError(
                tr("Delivery cannot be in the future.", "La livraison ne peut pas être future.")
            )
        return value


class Area(forms.ModelForm):
    parent = PlaceChoice(
        queryset=Place.objects.select_related("parent").order_by("country_id", "pk"), required=False
    )

    class Meta:
        model = Place
        fields = ("country", "parent", "kind", "name_en", "name_fr")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["country"].queryset = Country.objects.order_by("name_" + get_language())
        self.fields["country"].label = tr("Country", "Pays")
        self.fields["parent"].label = tr("Parent area (optional)", "Zone parente (facultatif)")
        self.fields["kind"].label = tr("Local unit type", "Type d’unité territoriale")
        self.fields["name_en"].label = tr("English name", "Nom anglais")
        self.fields["name_fr"].label = tr("French name", "Nom français")

    def clean(self):
        data = super().clean()
        country = data.get("country")
        if data.get("parent") and data["parent"].country != country:
            self.add_error(
                "parent",
                tr(
                    "Select a parent within the same country.",
                    "Choisissez une zone parente dans le même pays.",
                ),
            )
        if (
            country
            and data.get("name_en")
            and Place.objects.filter(
                country=country, parent=data.get("parent"), name_en__iexact=data["name_en"]
            ).exists()
        ):
            self.add_error("name_en", tr("This area already exists.", "Cette zone existe déjà."))
        return data
