"""Bounded administration. Only the bootstrap command can create administrators."""

from django import forms
from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods, require_POST

from core.i18n import tr
from operations.services import audit

from .forms import EmailForm
from .models import ROLES, STAFF_ROLES, Challenge, Membership, Organization, Preference, valid_roles
from .security import throttled
from .services import issue, new_account
from .views import blocked, page


def require_admin(request):
    member = request.membership
    if not member or member.role != "admin" or member.organization.kind != "staff":
        raise PermissionDenied
    return member


def role_choices(lang, roles):
    return [(k, ROLES[k][lang == "fr"]) for k in roles if k != "admin"]


def orgs(admin):
    return Organization.objects.filter(
        Q(kind__in=["client", "supplier"]) | Q(pk=admin.organization_id)
    ).order_by("name", "pk")


def can_change(admin, user, memberships):
    return (
        user.pk != admin.user_id
        and not user.is_superuser
        and not user.is_staff
        and all(
            m.role != "admin"
            and (m.organization.kind != "staff" or m.organization_id == admin.organization_id)
            for m in memberships
        )
    )


def bump_generation(user):
    """A suspended and subsequently restored account cannot reuse a stale cookie."""
    pref, _ = Preference.objects.select_for_update().get_or_create(user=user)
    pref.generation += 1
    pref.save(update_fields=["generation"])
    Challenge.objects.filter(user=user).delete()


class InvitationForm(EmailForm):
    organization = forms.ModelChoiceField(queryset=Organization.objects.none())
    role = forms.ChoiceField()
    locale = forms.ChoiceField(choices=[("en", "English"), ("fr", "Français")])

    def __init__(self, *args, admin, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["organization"].label = self.t("Organization", "Organisation")
        self.fields["organization"].queryset = orgs(admin)
        self.fields["organization"].label_from_instance = lambda obj: f"{obj.name} · #{obj.pk}"
        self.fields["role"].choices = role_choices(self.lang, ROLES)
        self.fields["role"].label = self.t("Role", "Rôle")
        self.fields["locale"].label = self.t("Invitation language", "Langue de l’invitation")

    def clean(self):
        data = super().clean()
        org = data.get("organization")
        if org and data.get("role") not in valid_roles(org.kind):
            self.add_error(
                "role",
                self.t(
                    "Select a role for this organization type.",
                    "Sélectionnez un rôle adapté à cette organisation.",
                ),
            )
        return data


@require_http_methods(["GET", "POST"])
def invite(request):
    admin = require_admin(request)
    form = InvitationForm(
        request.POST if request.method == "POST" else None, admin=admin, lang=request.lang
    )
    if form.is_valid():
        data = form.cleaned_data
        if throttled(request, "invite", str(admin.pk), 20):
            return blocked(request)
        try:
            with transaction.atomic():
                user = new_account(
                    data["email"], data["organization"], data["role"], data["locale"]
                )
                issue(user, "enroll", data["locale"])
                audit(request.user, "account_invited", user, data["role"])
        except IntegrityError:
            form.add_error("email", tr("Account already exists.", "Ce compte existe déjà."))
        else:
            messages.success(request, tr("Invitation sent.", "Invitation envoyée."))
            return HttpResponseRedirect(f"/{request.lang}/accounts/access/")
    return page(
        request,
        tr("Invite a member", "Inviter un membre"),
        form,
        tr("Send invitation", "Envoyer l’invitation"),
    )


@require_http_methods(["GET"])
def access(request):
    admin = require_admin(request)
    q = request.GET.get("q", "").strip()[:150]
    role = request.GET.get("role", "")
    users = User.objects.filter(memberships__organization__in=orgs(admin)).prefetch_related(
        "memberships__organization"
    )
    if q:
        users = users.filter(
            Q(email__icontains=q) | Q(memberships__organization__name__icontains=q)
        )
    if role in ROLES:
        users = users.filter(memberships__role=role)
    state = request.GET.get("state", "")
    if state in ("active", "inactive"):
        users = users.filter(is_active=state == "active")
    results = Paginator(users.distinct().order_by("pk"), 20).get_page(request.GET.get("page"))
    for user in results:
        records = list(user.memberships.all())
        user.manageable = can_change(admin, user, records)
        user.scopes = [(m, ROLES[m.role][request.lang == "fr"]) for m in records]
        if records and records[0].role in ("supplier", "client"):
            user.external_kind = records[0].role
    return render(
        request,
        "accounts/access.html",
        {
            "q": q,
            "role": role,
            "state": state,
            "results": results,
            "roles": role_choices(request.lang, STAFF_ROLES),
            "filters": [(key, label[request.lang == "fr"]) for key, label in ROLES.items()],
        },
    )


@require_POST
def manage(request, pk):
    admin = require_admin(request)
    action = request.POST.get("action")
    if action == "recover" and throttled(request, "mail", str(pk), 4):
        return blocked(request)
    with transaction.atomic():
        user = get_object_or_404(User.objects.select_for_update(), pk=pk)
        memberships = list(user.memberships.select_for_update().select_related("organization"))
        if not memberships or not can_change(admin, user, memberships):
            raise PermissionDenied
        target = user
        reason = request.POST.get("reason", "").strip()
        if not reason or len(reason) > 250:
            messages.error(
                request,
                tr(
                    "Give a reason (up to 250 characters).",
                    "Précisez le motif (250 caractères au maximum).",
                ),
            )
            return HttpResponseRedirect(f"/{request.lang}/accounts/access/")
        if action == "recover":
            if user.is_active:
                purpose = "reset"
            elif not user.has_usable_password() and any(m.active for m in memberships):
                purpose = "enroll"
            else:
                raise PermissionDenied
            issue(user, purpose, getattr(getattr(user, "preference", None), "locale", request.lang))
        elif action in ("suspend", "activate"):
            if not user.has_usable_password() or user.is_active == (action == "activate"):
                raise PermissionDenied
            user.is_active = action == "activate"
            user.save(update_fields=["is_active"])
        elif action == "grant":
            # A grant may extend a client's or supplier's scope only within its
            # own account type. Staff cannot join a trading organization.
            kind = memberships[0].organization.kind
            org_id = request.POST.get("organization", "")
            if kind not in ("client", "supplier") or not org_id.isdecimal() or len(org_id) > 18:
                raise PermissionDenied
            org = get_object_or_404(Organization, pk=int(org_id), kind=kind)
            if any(m.organization_id == org.pk for m in memberships):
                raise PermissionDenied
            target = Membership.objects.create(user=user, organization=org, role=kind)
        elif action in ("revoke", "restore", "role"):
            target = next(
                (m for m in memberships if str(m.pk) == request.POST.get("membership")), None
            )
            if not target:
                raise PermissionDenied
            if action == "role":
                role = request.POST.get("role")
                if (
                    target.organization_id != admin.organization_id
                    or role not in STAFF_ROLES
                    or role == "admin"
                ):
                    raise PermissionDenied
                reason = f"{target.role} → {role} · {reason}"
                target.role = role
            else:
                target.active = action == "restore"
            target.save()
        else:
            raise PermissionDenied
        if action != "recover":
            bump_generation(user)
        audit(request.user, "access_" + action, target, reason)
    messages.success(request, tr("Access action recorded.", "Opération enregistrée."))
    return HttpResponseRedirect(f"/{request.lang}/accounts/access/")
