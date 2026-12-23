"""T02 browser-level account lifecycle, privilege boundaries and session revocation."""

import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from operations.models import AuditEvent, Delivery

from .models import Challenge, Membership, Organization, Preference
from .security import client_address, local_destination, throttled

PASSWORD = "Dedicated-testing-credential!"
EMAIL = "client@example.invalid"


def last_code():
    return re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body)[0]


def last_link():
    return urlsplit(mail.outbox[-1].body.splitlines()[-1]).path


def credentials(password=PASSWORD):
    return {"code": last_code(), "new_password1": password, "new_password2": password}


def member(role="client", email=EMAIL):
    user = User.objects.create_user(email, email, PASSWORD)
    org = Organization.objects.create(
        name="Test", kind=role if role in ("supplier", "client") else "staff"
    )
    return Membership.objects.create(user=user, organization=org, role=role)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class IdentityTests(TestCase):
    def test_bilingual_register_verify_login_reset_single_use(self):
        for lang, role in (("en", "supplier"), ("fr", "client")):
            with self.subTest(lang=lang):
                email = f"{role}@example.invalid"
                base = f"/{lang}/accounts/"
                register = base + "register/?next=%2Ffr%2Fcases%2Fnew%2F%3Fcategory%3DF04"
                data = {"email": email, "role": role, "organization": "Test", "notice": "on"}
                self.assertEqual(self.client.post(register, data).status_code, 200)
                user = User.objects.get(username=email)
                self.assertFalse(user.is_active)
                self.assertEqual(user.preference.locale, lang)
                self.assertTrue(user.preference.accepted_at)
                self.assertFalse(user.has_usable_password())
                verify = last_link()
                self.assertContains(self.client.get(verify), "new_password1")
                details = credentials()
                self.assertNotIn(details["code"], verify)
                result = self.client.post(verify, details)
                self.assertEqual(result.status_code, 302)
                self.assertEqual(self.client.post(verify, details).status_code, 400)
                self.assertEqual(
                    Delivery.objects.filter(membership__user=user, event="registered").count(), 2
                )
                saved = self.client.post(result.url, {"email": email, "password": PASSWORD})
                self.assertEqual(saved.url, "/fr/cases/new/?category=F04")
                self.assertContains(self.client.get(base + "settings/"), email)
                resetter = Client()
                resetter.post(base + "reset/", {"email": email})
                link = last_link()
                self.assertEqual(resetter.post(link, credentials(PASSWORD + "v2")).status_code, 302)
                self.assertEqual(resetter.post(link, credentials(PASSWORD + "v3")).status_code, 400)
                self.assertEqual(self.client.get(base + "settings/").status_code, 302)
                self.assertEqual(
                    self.client.post(
                        base + "login/", {"email": email, "password": PASSWORD}
                    ).status_code,
                    200,
                )
                self.assertEqual(
                    self.client.post(
                        base + "login/?next=//outside.invalid",
                        {"email": email, "password": PASSWORD + "v2"},
                    ).url,
                    f"/{lang}/portal/",
                )
                self.assertEqual(self.client.get(base + "logout/").status_code, 405)
                self.assertEqual(self.client.post(base + "logout/").status_code, 302)

    def test_registration_cannot_grant_staff_or_join_existing_organization(self):
        existing = member()
        data = {
            "email": "new@example.invalid",
            "role": "admin",
            "organization": "Test",
            "notice": "on",
        }
        response = self.client.post("/en/accounts/register/", data)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(User.objects.count(), 1)
        data["role"] = "client"
        self.client.post("/en/accounts/register/", data)
        self.assertEqual(existing.organization.memberships.count(), 1)
        self.assertEqual(Organization.objects.count(), 2)

    def test_expired_and_invalid_confirmation_codes(self):
        member()
        self.client.post("/en/accounts/reset/", {"email": EMAIL})
        url = last_link()
        self.assertContains(
            self.client.post(
                url, {**credentials(), "code": "000000" if last_code() != "000000" else "000001"}
            ),
            "Invalid or expired",
        )
        Challenge.objects.update(expires_at=timezone.now())
        self.assertEqual(self.client.post(url, credentials()).status_code, 400)

    def test_staff_second_factor_is_bound_to_sign_in_browser_and_single_use(self):
        call_command("invite_staff", EMAIL, "admin", "--lang", "fr", verbosity=0)
        self.assertEqual(self.client.post(last_link(), credentials()).status_code, 302)
        response = self.client.post("/fr/accounts/login/", {"email": EMAIL, "password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        code = {"code": last_code()}
        self.assertContains(self.client.get(response.url), "Confirmer")
        self.assertEqual(Client().post(response.url, code).status_code, 400)
        result = self.client.post(response.url, code)
        self.assertEqual(result.url, "/fr/portal/")
        self.assertEqual(self.client.post(response.url, code).status_code, 400)
        self.assertContains(self.client.get("/fr/accounts/access/"), "Comptes et autorisations")

    def test_throttling_and_csrf(self):
        member()
        url = "/en/accounts/login/"
        data = {"email": EMAIL, "password": "incorrect"}
        self.assertEqual(Client(enforce_csrf_checks=True).post(url, data).status_code, 403)
        for _ in range(8):
            self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(self.client.post(url, data).status_code, 429)

    def test_update_preferences_change_password_and_revoke_other_sessions(self):
        client = member()
        other = Client()
        for browser in (other, self.client):
            browser.force_login(client.user)
        base = "/fr/accounts/"
        self.assertEqual(
            self.client.post(
                base + "settings/", {"locale": "fr", "phone": "123", "first_name": "Ada"}
            ).status_code,
            302,
        )
        pref = Preference.objects.get(user=client.user)
        self.assertEqual((pref.locale, pref.phone, pref.email), ("fr", "123", False))
        self.assertEqual(
            self.client.post(
                base + "password/",
                {
                    "old_password": PASSWORD,
                    "new_password1": PASSWORD + "v2",
                    "new_password2": PASSWORD + "v2",
                },
            ).status_code,
            302,
        )
        for browser in (other, self.client):
            self.assertEqual(browser.get(base + "settings/").status_code, 302)

    def test_switch_membership_and_reject_revoked_or_foreign_scope(self):
        first = member()
        second = Membership.objects.create(
            user=first.user,
            organization=Organization.objects.create(kind="client", name="Second"),
            role="client",
        )
        unauthorized = member("supplier", "supplier@example.invalid")
        self.client.force_login(first.user)
        url = "/en/accounts/switch/"
        self.assertEqual(self.client.post(url, {"membership": unauthorized.pk}).status_code, 403)
        self.assertEqual(self.client.post(url, {"membership": second.pk}).status_code, 302)
        response = self.client.get("/en/accounts/settings/")
        self.assertEqual(response.wsgi_request.membership.pk, second.pk)
        self.assertIn("no-store", response["Cache-Control"])
        Membership.objects.filter(pk=second.pk).update(active=False)
        self.assertEqual(self.client.get("/en/accounts/settings/").status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_only_admin_can_change_roles_and_never_self_grant(self):
        admin = member("admin", "admin@example.invalid")
        target = Membership.objects.create(
            organization=admin.organization,
            user=User.objects.create_user(EMAIL, EMAIL, PASSWORD),
            role="analyst",
        )
        self.client.force_login(admin.user)
        outsider = Client()
        outsider.force_login(target.user)
        base = "/en/accounts/access/"
        self.assertEqual(outsider.get(base).status_code, 403)
        data = {"action": "role", "role": "auditor", "reason": "Transfer", "membership": target.pk}
        self.assertEqual(self.client.post(base + f"{admin.user_id}/", data).status_code, 403)
        self.assertEqual(
            self.client.post(base + f"{target.user_id}/", {**data, "role": "admin"}).status_code,
            403,
        )
        self.assertEqual(self.client.post(base + f"{target.user_id}/", data).status_code, 302)
        target.refresh_from_db()
        self.assertEqual(target.role, "auditor")
        self.assertEqual(outsider.get("/en/accounts/settings/").status_code, 302)
        self.assertTrue(AuditEvent.objects.filter(action="access_role", actor=admin.user).exists())

    def test_suspend_reinstate_revoke_restore_invalidates_stale_sessions(self):
        admin = member("admin", "admin@example.invalid")
        target = member()
        self.client.force_login(admin.user)
        manage = f"/en/accounts/access/{target.user_id}/"
        for actions in (("suspend", "activate"), ("revoke", "restore")):
            stale = Client()
            stale.force_login(target.user)
            for action in actions:
                self.assertEqual(
                    self.client.post(
                        manage, {"action": action, "membership": target.pk, "reason": "Review"}
                    ).status_code,
                    302,
                )
            self.assertEqual(stale.get("/en/accounts/settings/").status_code, 302)

    def test_admin_invitation_and_organization_boundaries(self):
        admin = member("admin", "admin@example.invalid")
        target = member()
        other = Organization.objects.create(kind="client", name="Second")
        self.client.force_login(admin.user)
        base = "/en/accounts/access/"
        data = {
            "organization": other.pk,
            "email": "two@example.invalid",
            "role": "client",
            "locale": "fr",
        }
        self.assertContains(self.client.get(base + "invite/"), "Invite a member")
        self.assertEqual(self.client.post(base + "invite/", data).status_code, 302)
        self.assertIn("/fr/accounts/", last_link())
        self.assertEqual(
            self.client.post(
                base + f"{target.user_id}/",
                {"action": "grant", "organization": other.pk, "reason": "Approved"},
            ).status_code,
            302,
        )
        self.assertEqual(other.memberships.count(), 2)
        self.assertEqual(
            self.client.post(
                base + f"{target.user_id}/",
                {"action": "grant", "organization": admin.organization_id, "reason": "Invalid"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                base + f"{target.user_id}/", {"action": "recover", "reason": "Requested"}
            ).status_code,
            302,
        )
        self.assertEqual(mail.outbox[-1].to, [EMAIL])

    def test_only_local_redirects(self):
        for url in ("//outside.invalid", "https://outside.invalid", "/", "javascript:alert(1)"):
            self.assertEqual(local_destination(url), "")
        self.assertEqual(local_destination("/en/cases/"), "/en/cases/")


class ClientOrganizations(TestCase):
    def test_scoped_edit_and_stale_update(self):
        buyer = member()
        other = member(email="second@example.invalid")
        path = "/fr/accounts/organization/"
        self.client.force_login(buyer.user)
        data = dict(name="Coopérative", contact="Procurement", country="SN", email=EMAIL, version=0)
        self.assertContains(self.client.get(path), "Contact principal")
        self.assertEqual(self.client.post(path, data).status_code, 302)
        self.assertEqual(self.client.post(path, data).status_code, 409)
        self.assertContains(self.client.get("/en/accounts/organization/"), "Coopérative")
        self.client.force_login(other.user)
        self.assertNotContains(self.client.get(path), "Coopérative")
        self.client.force_login(member("supplier", "vendor@example.invalid").user)
        self.assertEqual(self.client.get(path).status_code, 403)


class ProxyLimitTests(TestCase):
    def request(self, value, peer="192.0.2.10"):
        return RequestFactory().get(
            "/", REMOTE_ADDR=peer, HTTP_X_REAL_IP=value, HTTP_X_FORWARDED_FOR="192.0.2.11"
        )

    @override_settings(TRUSTED_CLIENT_IP_PROXY=None)
    def test_direct_client_headers_ignored(self):
        self.assertEqual(client_address(self.request("203.0.113.1")), "192.0.2.10")

    @override_settings(TRUSTED_CLIENT_IP_PROXY=ip_address("192.0.2.10"))
    def test_only_accept_a_single_ip_from_known_peer(self):
        self.assertEqual(client_address(self.request("2001:db8::1", "192.0.2.2")), "192.0.2.2")
        for value in ("", "unknown", "192.0.2.1:80", "192.0.2.1, 192.0.2.2", "fe80::1%eth0"):
            self.assertEqual(client_address(self.request(value)), "192.0.2.10")
        self.assertEqual(client_address(self.request("2001:db8:0::1")), "2001:db8::1")
        self.assertEqual(client_address(self.request("::ffff:192.0.2.1")), "192.0.2.1")

    @override_settings(TRUSTED_CLIENT_IP_PROXY=ip_address("192.0.2.10"))
    def test_address_buckets_split_but_target_limit_is_shared(self):
        first, second = self.request("192.0.2.1"), self.request("192.0.2.2")
        for number in range(6):
            self.assertFalse(throttled(first, "login", str(number), 1))
        self.assertTrue(throttled(first, "login", "new", 1))
        self.assertTrue(throttled(second, "login", "0", 1))
        self.assertFalse(throttled(second, "login", "new", 1))
