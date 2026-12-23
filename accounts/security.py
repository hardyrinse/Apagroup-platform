"""Short-lived credentials and abuse controls for browser authentication."""

from ipaddress import ip_address

from django.conf import settings
from django.utils.crypto import salted_hmac
from django.utils.http import url_has_allowed_host_and_scheme


def local_destination(value):
    """Never allow the redirect after sign-in to leave the application."""
    if value.startswith(("/en/", "/fr/")) and url_has_allowed_host_and_scheme(
        value, allowed_hosts=set()
    ):
        return value
    return ""


def fingerprint(scope, value):
    return salted_hmac(scope, value, algorithm="sha256").hexdigest()


def client_address(request):
    """Trust one replacing proxy only. Reject chains, ports and IPv6 zone identifiers."""
    peer = request.META.get("REMOTE_ADDR", "")
    trusted = settings.TRUSTED_CLIENT_IP_PROXY
    if trusted is not None:
        value = request.META.get("HTTP_X_REAL_IP", "")
        try:
            if ip_address(peer) == trusted and "%" not in value:
                address = ip_address(value)
                return str(getattr(address, "ipv4_mapped", None) or address)
        except ValueError:
            pass
    return peer


def throttled(request, purpose, target, limit=8):
    """Share rolling sign-in limits across all web workers.

    Use the peer or a single proxy-validated address for the client. Keyed
    digests keep identifiers such as email addresses out of the rate table.
    """
    from datetime import timedelta

    from django.db import transaction
    from django.utils import timezone

    from .models import AttemptBucket

    now = timezone.now()
    cutoff = now - timedelta(minutes=10)
    AttemptBucket.objects.filter(started__lte=cutoff).delete()
    checks = [
        ("address", client_address(request), limit * 6),
        ("target", target, limit),
    ]
    with transaction.atomic():
        for kind, value, ceiling in checks:
            key = fingerprint(f"accounts.{purpose}.{kind}", value)
            bucket, _ = AttemptBucket.objects.select_for_update().get_or_create(
                key=key, defaults={"started": now}
            )
            if bucket.count >= ceiling:
                return True
            bucket.count += 1
            bucket.save(update_fields=["count"])
    return False
