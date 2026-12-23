from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from accounts.models import ROLES, Membership, Organization
from cases.models import Case

from .files import MAX_FILE, attach, validate


class Workspace(TestCase):
    def test_all_role_landings_and_links(self):
        for role in ROLES:
            kind = role if role in ("client", "supplier") else "staff"
            user = User.objects.create_user(role)
            org = Organization.objects.create(name=role, kind=kind)
            Membership.objects.create(user=user, role=role, organization=org)
            self.client.force_login(user)
            for locale in ["en", "fr"]:
                prefix = f"/{locale}/"
                page = self.client.get(prefix + "portal/")
                self.assertEqual(page.status_code, 200)
                for path, _ in page.context["links"]:
                    with self.subTest(role=role, path=path):
                        self.assertEqual(
                            self.client.get(prefix + path + "/", follow=True).status_code, 200
                        )
                self.assertIn("no-store", page.headers["Cache-Control"])
                self.assertIn("noindex", page.headers["X-Robots-Tag"])

    def test_unsupported_uploads(self):
        for name, payload, mime in [
            ("spec.txt", b"\x00", "text/plain"),
            ("spec.pdf", b"123", "application/pdf"),
            ("spec.exe", b"123", "text/plain"),
            ("spec.txt", b"abc", "image/png"),
            ("spec.txt", b"1" * (MAX_FILE + 1), "text/plain"),
        ]:
            with self.assertRaises(ValidationError):
                validate(SimpleUploadedFile(name, payload, content_type=mime))

    @override_settings(PRODUCTION=True)
    def test_no_production_clearance_without_scanner(self):
        from unittest.mock import patch

        org = Organization.objects.create(name="Test", kind="client")
        case = Case.objects.create(organization=org)
        client = User.objects.create_user("customer")
        Membership.objects.create(user=client, organization=org, role="client")
        with patch.dict("os.environ", {"APA_CLAMDSCAN": ""}):
            doc = attach(client, case, SimpleUploadedFile("sample.txt", b"Text"), "spec")
        self.assertEqual(doc.status, "quarantined")
        self.client.force_login(client)
        self.assertEqual(self.client.get(doc.download_url("en")).status_code, 404)
