from django import forms

from core.i18n import tr
from sitepages.models import Country, Taxon

from .models import FollowUp, SupplierProfile, evidence_labels, statuses


def directory_choices(lang, *, multiple):
    field = forms.ModelMultipleChoiceField if multiple else forms.ModelChoiceField
    name = f"name_{lang}"
    countries = field(
        queryset=Country.objects.order_by(name),
        label=tr("Operating countries", "Pays d’activité"),
        required=multiple,
    )
    capabilities = field(
        queryset=Taxon.objects.filter(active=True).order_by(name),
        label=tr("Capabilities", "Domaines de compétence"),
        required=multiple,
    )
    for choice in (countries, capabilities):
        choice.label_from_instance = lambda obj: obj.label(lang)
        if multiple:
            choice.help_text = tr(
                "Select one or more. Hold Ctrl or Command for multiple choices.",
                "Sélectionnez une ou plusieurs options. Maintenez Ctrl ou Cmd pour en choisir plusieurs.",
            )
    return countries, capabilities


class ProfileForm(forms.ModelForm):
    class Meta:
        model = SupplierProfile
        fields = [
            "contact",
            "email",
            "phone",
            "registration_country",
            "registration_number",
            "registered_address",
            "countries",
            "capabilities",
            "scope",
            "manufacturing",
            "manufacturing_countries",
            "distribution",
            "experience",
        ]
        widgets = {
            name: forms.Textarea(attrs={"rows": 3})
            for name in (
                "registered_address",
                "scope",
                "manufacturing",
                "distribution",
                "experience",
            )
        }

    def __init__(self, lang, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["contact"].label = tr("Contact name", "Nom du contact")
        self.fields["email"].label = tr("Contact email", "Courriel du contact")
        self.fields["phone"].label = tr("Phone (optional)", "Téléphone (facultatif)")
        self.fields["registration_country"] = forms.ModelChoiceField(
            queryset=Country.objects.order_by(f"name_{lang}"),
            label=tr("Country of registration", "Pays d’immatriculation"),
        )
        self.fields["registration_country"].label_from_instance = lambda obj: obj.label(lang)
        self.fields["countries"], self.fields["capabilities"] = directory_choices(
            lang, multiple=True
        )
        self.fields["registration_number"].label = tr(
            "Registration number (optional)", "Numéro d’immatriculation (facultatif)"
        )
        self.fields["registered_address"].label = tr(
            "Registered address (optional)", "Adresse du siège (facultatif)"
        )
        self.fields["manufacturing"].label = tr(
            "Manufacturing capacity (optional)", "Capacité de production (facultatif)"
        )
        self.fields["manufacturing_countries"] = forms.ModelMultipleChoiceField(
            queryset=Country.objects.order_by(f"name_{lang}"),
            required=False,
            label=tr("Countries of manufacture (optional)", "Pays de fabrication (facultatif)"),
            help_text=self.fields["countries"].help_text,
        )
        self.fields["distribution"].label = tr(
            "Distribution capacity (optional)", "Capacité de distribution (facultatif)"
        )
        self.fields["experience"].label = tr(
            "Prior experience (optional)", "Expérience antérieure (facultatif)"
        )
        self.fields["scope"].label = tr(
            "Products, services and delivery areas", "Produits, services et zones de livraison"
        )


class DirectoryForm(forms.Form):
    def __init__(self, lang, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["q"] = forms.CharField(
            required=False, max_length=120, label=tr("Organization", "Organisation")
        )
        self.fields["country"], self.fields["capability"] = directory_choices(lang, multiple=False)
        self.fields["manufacture"] = forms.ModelChoiceField(
            queryset=Country.objects.order_by(f"name_{lang}"),
            required=False,
            label=tr("Country of manufacture", "Pays de fabrication"),
        )
        self.fields["status"] = forms.ChoiceField(
            required=False,
            choices=[("", tr("All", "Tous"))] + list(statuses().items())[1:],
            label=tr("Status", "Statut"),
        )

    def filtered(self, qs):
        if not self.is_valid():
            return qs.none()
        for key, field in (
            ("q", "organization__name__icontains"),
            ("country", "countries"),
            ("capability", "capabilities"),
            ("manufacture", "manufacturing_countries"),
            ("status", "status"),
        ):
            if self.cleaned_data.get(key):
                qs = qs.filter(**{field: self.cleaned_data[key]})
        return qs


class EvidenceForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["description"] = forms.CharField(
            label=tr(
                "Certificate or evidence description", "Description du certificat ou justificatif"
            ),
            max_length=300,
        )
        for kind, label in evidence_labels().items():
            field = "file" if kind == "evidence" else kind
            self.fields[field] = forms.FileField(label=label, required=False)
        self.fields["file"].help_text = tr(
            "Choose at least one document. Each file may be up to 5 MB. Use UTF-8 text (.txt) locally. PDF, PNG and JPEG require scan clearance before review.",
            "Joignez au moins un document. 5 Mo maximum par fichier. En local, utilisez du texte UTF-8 (.txt). Les formats PDF, PNG et JPEG nécessitent une analyse avant examen.",
        )
        self.fields["certificate_scope"] = forms.CharField(
            max_length=180, required=False, label=tr("Certificate scope", "Portée du certificat")
        )
        self.fields["valid_until"] = forms.DateField(
            required=False,
            label=tr(
                "Certificate expiry (if applicable)", "Expiration du certificat (le cas échéant)"
            ),
            widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        )
        self.fields["confirmed"] = forms.BooleanField(
            label=tr(
                "I confirm the accuracy of my profile and evidence.",
                "Je confirme l’exactitude de mon profil et du justificatif.",
            )
        )

    def clean(self):
        data = super().clean()
        documents = {}
        for kind in evidence_labels():
            field = "file" if kind == "evidence" else kind
            if len(self.files.getlist(field)) > 1:
                self.add_error(field, tr("Choose a single file.", "Choisissez un seul fichier."))
            elif data.get(field):
                documents[kind] = data[field]
        if not documents:
            raise forms.ValidationError(
                tr("Attach at least one document.", "Joignez au moins un document.")
            )
        if "certificate" not in documents and (
            data.get("certificate_scope") or data.get("valid_until")
        ):
            self.add_error("certificate", tr("Attach the certificate.", "Joignez le certificat."))
        data["documents"] = documents
        return data


class DecisionForm(forms.Form):
    def __init__(self, current, *args, **kwargs):
        super().__init__(*args, **kwargs)
        options = ["suspended"] if current == "verified" else ["verified", "rejected"]
        self.fields["decision"] = forms.ChoiceField(
            label=tr("Decision", "Décision"),
            choices=[("", "—")] + [(key, statuses()[key]) for key in options],
        )
        self.fields["reason"] = forms.CharField(
            label=tr(
                "Checks performed, scope and reason (shared with supplier)",
                "Contrôles effectués, portée et motif (communiqués au fournisseur)",
            ),
            widget=forms.Textarea(attrs={"rows": 3}),
            max_length=1000,
            min_length=10,
        )
        self.fields["checked"] = forms.BooleanField(
            label=tr(
                "I reviewed the evidence and declare no conflict of interest.",
                "J’ai vérifié le justificatif et déclare ne pas avoir de conflit d’intérêts.",
            )
        )


class FollowUpForm(forms.ModelForm):
    class Meta:
        model = FollowUp
        fields = ["due"]
        widgets = {"due": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["task_action"] = forms.CharField(
            max_length=500,
            label=tr(
                "Engagement or next action (internal)", "Échange ou prochaine action (interne)"
            ),
        )
        self.fields["due"].label = tr("Due date", "Date prévue")


class OutcomeForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["outcome"] = forms.CharField(max_length=500, label=tr("Outcome", "Résultat"))
