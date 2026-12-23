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

    def test_local_scanner_protocol_requires_explicit_verdict(self):
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from tempfile import TemporaryDirectory

        from .files import scan_socket

        with TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as server:
            path = folder + "/test"
            self.assertEqual(scan_socket(path, b"data"), "quarantined")
            server.bind(path)
            server.listen()
            server.settimeout(3)

            def respond(verdict):
                connection, _ = server.accept()
                with connection:
                    connection.settimeout(3)
                    with connection.makefile("rb") as stream:
                        self.assertEqual(stream.read(10), b"zINSTREAM\0")
                        self.assertEqual(stream.read(4), bytes([0, 0, 0, 4]))
                        self.assertEqual(stream.read(4), b"data")
                        self.assertEqual(stream.read(4), bytes(4))
                        connection.sendall(verdict)

            with ThreadPoolExecutor(1) as pool:
                for reply, expected in [
                    (b"stream: OK\0", "cleared"),
                    (b"stream: flagged FOUND\0", "quarantined"),
                    (b"stream: OK", "quarantined"),
                    (b"ERROR\0", "quarantined"),
                ]:
                    task = pool.submit(respond, reply)
                    self.assertEqual(scan_socket(path, b"data"), expected)
                    task.result()
