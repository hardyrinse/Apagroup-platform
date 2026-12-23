from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from core.i18n import tr
from operations.services import audit, notify

from .forms import (
    CodeForm,
    EmailForm,
    NewPasswordForm,
    ProfileForm,
    RegisterForm,
    SignInForm,
)
from .middleware import grants
from .models import ROLES, Challenge, Organization, Preference
from .security import local_destination, throttled
from .services import code_matches, issue, new_account

get_post = require_http_methods(["GET", "POST"])


def page(request, title, form=None, action="", intro="", links=(), status=200, **kwargs):
    return render(
        request,
        "accounts/form.html",
        {
            "title": title,
            "fr": request.lang == "fr",
            "form": form,
            "action": action,
            "intro": intro,
            "links": links,
            **kwargs,
        },
        status=status,
    )


def blocked(request):
    return page(
        request,
        tr("Too many attempts", "Trop de tentatives"),
        intro=tr("Try again in ten minutes.", "Réessayez dans dix minutes."),
        status=429,
    )


def destination(request):
    dest = local_destination(request.GET.get("next", ""))
    return dest if len(dest) <= 512 else ""


def address(request, route, dest=""):
    suffix = "?" + urlencode({"next": dest}) if dest else ""
    return f"/{request.lang}/accounts/{route}/{suffix}"


def sign_in_link(request, dest=""):
    return (address(request, "login", dest), tr("Sign in", "Connexion"))


def welcome(request, user, dest):
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    audit(user, "login", user)
    return HttpResponseRedirect(dest or f"/{request.lang}/portal/")


@sensitive_post_parameters()
@get_post
def sign_in(request):
    dest = destination(request)
    if request.membership:
        return HttpResponseRedirect(f"/{request.lang}/portal/")
    form = SignInForm(request.POST if request.method == "POST" else None, lang=request.lang)
    if form.is_valid():
        email = form.cleaned_data["email"]
        if throttled(request, "login", email):
            return blocked(request)
        with transaction.atomic():
            account = User.objects.select_for_update().filter(username=email).first()
            user = authenticate(request, username=email, password=form.cleaned_data["password"])
            memberships = grants(user) if user and account == user else []
            if memberships:
                if any(m.organization.kind == "staff" for m in memberships):
                    challenge = issue(user, "login", request.lang, dest)
                    request.session.cycle_key()
                    request.session["login_challenge"] = str(challenge.nonce)
                    return HttpResponseRedirect(address(request, f"confirm/{challenge.nonce}"))
                return welcome(request, user, dest)
        form.add_error(
            None,
            tr(
                "Sign-in failed. Check your details and email verification.",
                "Échec de connexion. Vérifiez vos identifiants et la confirmation de votre adresse.",
            ),
        )
    role = "&role=supplier" if request.GET.get("role") == "supplier" else ""
    register_url = address(request, "register", dest)
    if role:
        register_url += role if dest else "?role=supplier"
    return page(
        request,
        tr("Sign in", "Connexion"),
        form,
        tr("Sign in", "Se connecter"),
        links=[
            (register_url, tr("Create an account", "Créer un compte")),
            (
                address(request, "reset", dest),
                tr(
                    "Forgot password or need a new verification code?",
                    "Mot de passe oublié ou nouveau code de vérification ?",
                ),
            ),
        ],
    )


@get_post
def request_link(request, register=False):
    dest = destination(request)
    initial = {"role": "supplier" if request.GET.get("role") == "supplier" else "client"}
    cls = RegisterForm if register else EmailForm
    form = cls(
        request.POST if request.method == "POST" else None,
        lang=request.lang,
        initial=initial,
    )
    if form.is_valid():
        data = form.cleaned_data
        email = data["email"]
        if throttled(request, "mail", email, 4):
            return blocked(request)
        with transaction.atomic():
            user = User.objects.select_for_update().filter(username=email).first()
            if register and user is None:
                try:
                    with transaction.atomic():
                        org = Organization.objects.create(
                            name=data["organization"], kind=data["role"]
                        )
                        user = new_account(email, org, data["role"], request.lang, consent=True)
                except IntegrityError:
                    # A concurrent registration already reserved this address.
                    user = User.objects.select_for_update().get(username=email)
            if user and grants(user):
                if user.is_active and not register:
                    issue(user, "reset", request.lang, dest)
                elif not user.is_active and not user.has_usable_password():
                    issue(user, "enroll", request.lang, dest)
        return page(
            request,
            tr("Check your inbox", "Consultez votre messagerie"),
            intro=tr(
                "If eligible, you’ll receive a link and confirmation code. If already registered, sign in or reset your password.",
                "Si votre dossier le permet, vous recevrez un lien et un code. Si vous avez déjà un compte, connectez-vous ou réinitialisez votre mot de passe.",
            ),
            links=[
                sign_in_link(request, dest),
                (
                    address(request, "reset", dest),
                    tr("Reset password", "Réinitialiser le mot de passe"),
                ),
            ],
        )
    if register:
        return page(
            request,
            tr("Create your account", "Créer un compte"),
            form,
            tr("Verify email", "Vérifier mon adresse"),
            intro=tr(
                "Registration does not guarantee verification, an invitation or a contract.",
                "L’inscription ne garantit ni la validation du dossier, ni une invitation, ni l’obtention d’un contrat.",
            ),
            links=[sign_in_link(request, dest)],
        )
    return page(
        request,
        tr("Recover access", "Récupérer l’accès"),
        form,
        tr("Send instructions", "Envoyer les instructions"),
        links=[sign_in_link(request, dest)],
    )


def expired(request):
    return page(
        request,
        tr("Invalid or expired code", "Code invalide ou expiré"),
        links=[
            (
                address(request, "reset"),
                tr("Request another code", "Demander un autre code"),
            ),
            sign_in_link(request),
        ],
        status=400,
    )


@sensitive_post_parameters()
@get_post
def confirm(request, nonce):
    uid = Challenge.objects.filter(nonce=nonce).values_list("user_id", flat=True).first()
    if not uid:
        return expired(request)
    is_post = request.method == "POST"
    if is_post and throttled(request, "code", str(uid)):
        return blocked(request)
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=uid)
        challenge = (
            Challenge.objects.select_for_update()
            .filter(user=user, nonce=nonce, expires_at__gt=timezone.now())
            .first()
        )
        if not challenge or not grants(user):
            return expired(request)
        data = request.POST if is_post else None
        staff_login = challenge.purpose == "login"
        if staff_login:
            if not user.is_active or request.session.get("login_challenge") != str(nonce):
                return expired(request)
            form = CodeForm(data, lang=request.lang)
            title = tr("Confirm sign-in", "Confirmer la connexion")
            action = tr("Sign in", "Se connecter")
        else:
            enrolling = challenge.purpose == "enroll"
            if enrolling and (user.is_active or user.has_usable_password()):
                return expired(request)
            if not enrolling and not user.is_active:
                return expired(request)
            form = NewPasswordForm(user, data, lang=request.lang)
            title = (
                tr("Create a password", "Créer un mot de passe")
                if enrolling
                else tr("Reset your password", "Réinitialiser le mot de passe")
            )
            action = tr("Save password", "Enregistrer le mot de passe")
        if form.is_valid():
            if not code_matches(challenge, form.cleaned_data["code"]):
                form.add_error("code", tr("Invalid or expired code.", "Code invalide ou expiré."))
            else:
                dest = local_destination(challenge.destination)
                if staff_login:
                    challenge.delete()
                    del request.session["login_challenge"]
                    return welcome(request, user, dest)
                # Password changes invalidate old sessions and all pending challenges.
                Challenge.objects.filter(user=user).delete()
                user.is_active = True
                form.save()
                if enrolling:
                    audit(user, "email_verified", user)
                    for membership in grants(user):
                        notify(
                            user,
                            "registered",
                            membership,
                            "Your account is active.",
                            "Votre compte est actif.",
                        )
                else:
                    audit(user, "password_reset", user)
                messages.success(
                    request,
                    tr(
                        "Password saved. Sign in to continue.",
                        "Mot de passe enregistré. Connectez-vous pour continuer.",
                    ),
                )
                return HttpResponseRedirect(address(request, "login", dest))
    return page(
        request,
        title,
        form,
        action,
        intro=tr(
            "Enter the code sent to your email address.",
            "Saisissez le code envoyé à votre adresse électronique.",
        ),
        links=[sign_in_link(request)],
    )


@require_POST
def sign_out(request):
    if request.membership:
        audit(request.user, "logout", request.user)
    logout(request)
    return HttpResponseRedirect(f"/{request.lang}/")


@get_post
def settings(request):
    if not request.membership:
        return HttpResponseRedirect(address(request, "login", request.path))
    user = request.user
    pref, _ = Preference.objects.get_or_create(user=user)
    initial = {k: getattr(pref, k) for k in ("locale", "phone", "title", "email")}
    initial.update(first_name=user.first_name, last_name=user.last_name)
    form = ProfileForm(
        request.POST if request.method == "POST" else None,
        lang=request.lang,
        initial=initial,
    )
    if form.is_valid():
        with transaction.atomic():
            user.first_name = form.cleaned_data["first_name"]
            user.last_name = form.cleaned_data["last_name"]
            user.save(update_fields=["first_name", "last_name"])
            for k in ("locale", "phone", "title", "email"):
                setattr(pref, k, form.cleaned_data[k])
            pref.save(update_fields=["locale", "phone", "title", "email"])
            audit(user, "profile_updated", user)
        messages.success(request, tr("Preferences updated.", "Préférences enregistrées."))
        return HttpResponseRedirect(request.path)
    options = [(m, ROLES[m.role][request.lang == "fr"]) for m in grants(user)]
    return page(
        request,
        tr("Account settings", "Paramètres du compte"),
        form,
        tr("Save", "Enregistrer"),
        intro=user.email,
        options=options,
        links=[
            (
                address(request, "password"),
                tr("Change password", "Modifier mon mot de passe"),
            )
        ],
    )


@sensitive_post_parameters()
@get_post
def change_password(request):
    from django.contrib.auth.forms import PasswordChangeForm

    if not request.membership:
        raise PermissionDenied
    if request.method == "POST" and throttled(request, "change", str(request.user.pk)):
        return blocked(request)
    form = PasswordChangeForm(request.user, request.POST if request.method == "POST" else None)
    if form.is_valid():
        if len(form.cleaned_data["new_password1"]) > 256:
            form.add_error(
                "new_password1",
                tr("Maximum 256 characters.", "Maximum 256 caractères."),
            )
        else:
            with transaction.atomic():
                user = form.save(commit=False)
                user.save(update_fields=["password"])
                Challenge.objects.filter(user=user).delete()
                audit(user, "password_changed", user)
            logout(request)
            messages.success(
                request,
                tr(
                    "Sign in with your new password.",
                    "Connectez-vous avec votre nouveau mot de passe.",
                ),
            )
            return HttpResponseRedirect(address(request, "login"))
    return page(
        request,
        tr("Change password", "Modifier mon mot de passe"),
        form,
        tr("Save", "Enregistrer"),
    )


@require_POST
def switch(request):
    if not request.membership:
        raise PermissionDenied
    member = next(
        (m for m in grants(request.user) if str(m.pk) == request.POST.get("membership")),
        None,
    )
    if not member:
        raise PermissionDenied
    request.session.cycle_key()
    request.session["scope"] = member.pk
    audit(request.user, "organization_switched", member)
    return HttpResponseRedirect(f"/{request.lang}/portal/")


@get_post
@transaction.atomic
def organization_profile(request):
    from .forms import ClientForm
    from .models import ClientProfile

    if not request.membership or request.membership.role != "client":
        raise PermissionDenied
    org = Organization.objects.select_for_update().get(pk=request.membership.organization_id)
    profile = ClientProfile.objects.filter(organization=org).first() or ClientProfile(
        organization=org, email=request.user.email
    )
    version = profile.version
    form = ClientForm(
        request.POST if request.method == "POST" else None,
        lang=request.lang,
        instance=profile,
        initial={"name": org.name, "version": version},
    )
    status = 200
    if form.is_valid():
        if version != form.cleaned_data["version"]:
            status = 409
            form.add_error(
                None,
                tr(
                    "Another member saved changes. Reload before editing.",
                    "Un membre a apporté des modifications. Rechargez la page avant de modifier.",
                ),
            )
        else:
            org.name = form.cleaned_data["name"]
            org.save(update_fields=["name"])
            profile.version += 1
            form.save()
            audit(request.user, "client_profile_saved", profile)
            messages.success(request, tr("Organization saved.", "Organisation enregistrée."))
            return HttpResponseRedirect(request.path)
    return page(
        request,
        tr("Organization profile", "Profil de l’organisation"),
        form,
        tr("Save", "Enregistrer"),
        status=status,
    )
