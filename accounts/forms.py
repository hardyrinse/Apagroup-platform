from django import forms
from django.contrib.auth.forms import SetPasswordForm

from .models import ClientProfile


class LocalizedForm(forms.Form):
    def __init__(self, data=None, *, lang, **kwargs):
        super().__init__(data, **kwargs)
        self.lang = lang

    def t(self, en, fr):
        return fr if self.lang == "fr" else en


class EmailForm(LocalizedForm):
    email = forms.EmailField(
        max_length=150,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].label = self.t("Email address", "Adresse électronique")

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class SignInForm(EmailForm):
    password = forms.CharField(
        strip=False,
        max_length=256,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password"].label = self.t("Password", "Mot de passe")


class RegisterForm(EmailForm):
    role = forms.ChoiceField()
    organization = forms.CharField(max_length=140)
    notice = forms.BooleanField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].label = self.t("Account type", "Type de compte")
        self.fields["role"].choices = [
            ("client", "Client"),
            ("supplier", self.t("Supplier", "Fournisseur")),
        ]
        self.fields["organization"].label = self.t("Organization", "Organisation")
        self.fields["notice"].label = self.t(
            "I agree to the use of this information for account administration.",
            "J’accepte le traitement de ces données pour la gestion du compte.",
        )


class CodeForm(LocalizedForm):
    code = forms.RegexField(
        regex=r"^[0-9]{6}$",
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["code"].label = self.t("Six-digit code", "Code à six chiffres")


class NewPasswordForm(SetPasswordForm):
    code = CodeForm.base_fields["code"]

    def __init__(self, *args, lang, **kwargs):
        super().__init__(*args, **kwargs)
        self.lang = lang
        self.fields["code"].label = CodeForm(lang=lang).fields["code"].label
        self.order_fields(["code", "new_password1", "new_password2"])

    def clean_new_password1(self):
        password = self.cleaned_data["new_password1"]
        if len(password) > 256:
            raise forms.ValidationError(
                "Maximum 256 caractères." if self.lang == "fr" else "Maximum 256 characters."
            )
        return password


class ProfileForm(LocalizedForm):
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    title = forms.CharField(max_length=100, required=False)
    phone = forms.CharField(
        max_length=32, required=False, widget=forms.TextInput(attrs={"type": "tel"})
    )
    locale = forms.ChoiceField(choices=[("en", "English"), ("fr", "Français")])
    email = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "first_name": ("Given name", "Prénom"),
            "last_name": ("Family name", "Nom"),
            "title": ("Job title", "Fonction"),
            "phone": ("Phone", "Téléphone"),
            "locale": ("Preferred language", "Langue préférée"),
            "email": (
                "Email me about activity in my workspace",
                "Recevoir les notifications d’activité par courriel",
            ),
        }
        for name, pair in labels.items():
            self.fields[name].label = self.t(*pair)


class ClientForm(forms.ModelForm):
    name = forms.CharField(max_length=140)
    version = forms.IntegerField(widget=forms.HiddenInput)

    class Meta:
        model = ClientProfile
        fields = ("name", "contact", "email", "country", "department", "address")
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, lang, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["country"].queryset = self.fields["country"].queryset.order_by("name_" + lang)
        for name, en, fr in [
            ("name", "Organization name", "Nom de l’organisation"),
            ("contact", "Main contact", "Contact principal"),
            ("email", "Contact email", "Courriel de contact"),
            ("country", "Country", "Pays"),
            ("department", "Department", "Service"),
            ("address", "Postal address", "Adresse postale"),
        ]:
            self.fields[name].label = fr if lang == "fr" else en
