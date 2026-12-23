"""One current organization per session. Recheck grants on every request."""

from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.utils.cache import add_never_cache_headers

from .models import valid_roles
from .security import fingerprint


def grants(user):
    return [
        m
        for m in user.memberships.select_related("organization").filter(active=True).order_by("pk")
        if m.role in valid_roles(m.organization.kind)
    ]


def stamp(user, memberships):
    scopes = [(m.pk, m.organization_id, m.role, m.changed_at.isoformat()) for m in memberships]
    version = getattr(getattr(user, "preference", None), "generation", 0)
    return fingerprint("accounts.session", repr((user.pk, version, scopes)))


@receiver(user_logged_in)
def bind_session(sender, request, user, **kwargs):
    if request is not None:
        memberships = grants(user)
        request.session["authority"] = stamp(user, memberships)
        if memberships:
            request.session["scope"] = memberships[0].pk


class MembershipMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.membership = None
        private = request.user.is_authenticated
        if private:
            memberships = grants(request.user)
            if request.session.get("authority") == stamp(request.user, memberships):
                request.membership = next(
                    (m for m in memberships if m.pk == request.session.get("scope")),
                    None,
                )
            if request.membership is None:
                logout(request)
        response = self.get_response(request)
        if private or "/accounts/" in request.path:
            add_never_cache_headers(response)
        return response
