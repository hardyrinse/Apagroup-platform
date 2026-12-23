"""Use Django's password and session support with one-time mail challenges."""

import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from .middleware import grants, stamp
from .models import Challenge, Membership, Organization, Preference
from .security import fingerprint


def code_digest(challenge, code):
    user = challenge.user
    return fingerprint(
        f"accounts.{challenge.purpose}.{challenge.nonce}",
        f"{stamp(user, grants(user))}:{user.get_session_auth_hash()}:{code}",
    )


def code_matches(challenge, code):
    return challenge.expires_at > timezone.now() and constant_time_compare(
        challenge.digest, code_digest(challenge, code)
    )


def issue(user, purpose, lang, destination=""):
    """Called while holding the user row lock. The code never enters logs or URLs."""
    code = f"{secrets.randbelow(1000000):06}"
    challenge = Challenge(user=user, purpose=purpose, nonce=uuid.uuid4())
    seconds = 300 if purpose == "login" else settings.PASSWORD_RESET_TIMEOUT
    challenge.digest = code_digest(challenge, code)
    challenge.expires_at = timezone.now() + timedelta(seconds=seconds)
    challenge.destination = destination
    Challenge.objects.filter(user=user, purpose=purpose).delete()
    challenge.save()
    path = f"/{lang}/accounts/confirm/{challenge.nonce}/"
    title = {
        "login": ("Confirm sign-in", "Confirmez la connexion"),
        "enroll": (
            "Verify your email and create a password",
            "Vérifiez votre adresse et créez un mot de passe",
        ),
        "reset": ("Reset your password", "Réinitialisez votre mot de passe"),
    }[purpose][lang == "fr"]
    text = (
        f"Code valable pendant {seconds // 60} min : {code}\nNe communiquez ce code à personne."
        if lang == "fr"
        else f"Code valid for {seconds // 60} min: {code}\nDo not share this code."
    )
    if purpose != "login":
        text += f"\n{settings.SITE_URL.rstrip('/')}{path}"
    send_mail(f"APA Group · {title}", f"{title}\n\n{text}", None, [user.email])
    return challenge


def new_account(email, organization, role, lang, consent=False):
    """Only a verified recipient can set credentials and activate this account."""
    user = User.objects.create_user(username=email, email=email, is_active=False)
    Preference.objects.create(
        user=user,
        locale=lang,
        notice="account-v1" if consent else "",
        accepted_at=timezone.now() if consent else None,
    )
    Membership.objects.create(user=user, organization=organization, role=role)
    return user


@transaction.atomic
def invite_staff(email, role, lang, actor=None):
    from operations.services import audit

    org, _ = Organization.objects.get_or_create(kind="staff", name="APA Group")
    user = new_account(email, org, role, lang)
    issue(user, "enroll", lang)
    audit(actor, "staff_invited", user, role)
    return user
