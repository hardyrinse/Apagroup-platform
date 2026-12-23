from decimal import Decimal

import pycountry
from django import forms

from core.i18n import tr
from sitepages.models import Country


class IssueForm(forms.Form):
    """Each selected supplier receives the same versioned lots and criteria."""

    def __init__(self, *args, suppliers, amending=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.update(
            terms=forms.CharField(
                label=tr(
                    "Specifications shared with suppliers",
                    "Spécifications communiquées aux fournisseurs",
                ),
                max_length=6000,
                widget=forms.Textarea,
            ),
            criteria=forms.CharField(
                label=tr("Evaluation criteria", "Critères d’évaluation"),
                max_length=3000,
                widget=forms.Textarea,
            ),
            closes=forms.DateTimeField(
                label=tr("Closing time · UTC", "Clôture · UTC"),
                widget=forms.DateTimeInput(
                    format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}
                ),
            ),
            opens=forms.DateTimeField(
                label=tr("Earliest opening · UTC", "Ouverture au plus tôt · UTC"),
                widget=forms.DateTimeInput(
                    format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}
                ),
            ),
            recipients=forms.ModelMultipleChoiceField(
                queryset=suppliers,
                label=tr(
                    "Shortlist of verified suppliers",
                    "Présélection de fournisseurs vérifiés",
                ),
            ),
            attachment=forms.FileField(
                required=False,
                label=tr(
                    "Public-to-invitees specification (.txt)",
                    "Cahier des charges destiné aux invités (.txt)",
                ),
            ),
        )
        if amending:
            self.fields["reason"] = forms.CharField(
                label=tr("Reason for revision", "Motif de révision"), max_length=500
            )

    def clean(self):
        data = super().clean()
        if data.get("opens") and data.get("closes") and data["opens"] < data["closes"]:
            self.add_error(
                "opens",
                tr(
                    "Opening must follow the deadline.",
                    "L’ouverture doit avoir lieu à partir de la clôture.",
                ),
            )
        return data


class LotForm(forms.Form):
    description = forms.CharField(max_length=260)
    quantity = forms.DecimalField(min_value=Decimal("0.001"), max_digits=12, decimal_places=3)
    unit = forms.CharField(max_length=48)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["description"].label = tr("Item", "Article")
        self.fields["quantity"].label = tr("Quantity", "Quantité")
        self.fields["unit"].label = tr("Unit", "Unité")


Lots = forms.formset_factory(
    LotForm, min_num=1, extra=2, max_num=50, validate_max=True, can_delete=True
)


class QuoteForm(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput())

    def __init__(self, *args, lots, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.update(
            currency=forms.ChoiceField(
                choices=[("", "—")]
                + [
                    (c.alpha_3, c.alpha_3)
                    for c in sorted(pycountry.currencies, key=lambda c: c.alpha_3)
                ],
                label=tr("Currency", "Devise"),
            ),
            tax=forms.CharField(max_length=240, label=tr("Taxes and basis", "Taxes et assiette")),
            freight=forms.CharField(
                max_length=240, label=tr("Freight terms", "Conditions de transport")
            ),
            lead_days=forms.IntegerField(
                min_value=0,
                max_value=3650,
                label=tr("Lead time in days", "Délai en jours"),
            ),
        )
        self.countries = list(Country.objects.order_by("code"))
        codes = [("", "—")] + [(country.pk, country.pk) for country in self.countries]
        for lot in lots:
            self.fields[f"price_{lot.pk}"] = forms.DecimalField(
                label=f"{tr('Unit price', 'Prix unitaire')} · {lot.description} / {lot.unit}",
                min_value=Decimal(0),
                max_digits=14,
                decimal_places=4,
            )
            for name, en, fr in [
                ("origin", "Country of origin", "Pays d’origine"),
                ("manufacture", "Manufacturing country", "Pays de fabrication"),
            ]:
                self.fields[f"{name}_{lot.pk}"] = forms.ChoiceField(
                    label=f"{tr(en, fr)} · {lot.description}",
                    required=False,
                    choices=codes,
                    widget=forms.TextInput(
                        attrs={"list": "country-codes", "maxlength": 2, "placeholder": "ISO 3166-1"}
                    ),
                )
        self.fields["notes"] = forms.CharField(
            max_length=3000,
            widget=forms.Textarea,
            required=False,
            label=tr("Offer details", "Précisions sur l’offre"),
        )
        self.fields["attachment"] = forms.FileField(
            required=False,
            label=tr("Replace supporting document (.txt)", "Remplacer le justificatif (.txt)"),
        )
