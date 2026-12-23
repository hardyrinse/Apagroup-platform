"""Supplier acceptance journeys through the same forms and access middleware as the portal."""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from accounts.models import Membership, Organization
from core.models import Document
from operations.models import AuditEvent, Delivery
from sitepages.models import Interest, Page

from .models import Evidence, FollowUp, Review, SupplierProfile


class SupplierJourney(TestCase):
    home = "/fr/relations/"

    def setUp(self):
        self.vendor = self.member("vendor", "supplier")
        self.other = self.member("second", "supplier")
        self.officer = self.member("officer", "officer")
        self.verifier = self.member("reviewer", "verifier")
        self.deputy = self.member("deputy", "verifier")
        self.profile_fields = {
            "contact": "A. Test",
            "email": "vendor@example.invalid",
            "registration_country": "KE",
            "countries": ["KE", "SN"],
            "capabilities": ["F04"],
            "scope": "Equipment and service for schools",
        }
        self.login(self.vendor)
        self.assertContains(self.client.get(self.home), "Enregistrer le profil")
        response = self.client.post(
            self.home, {"action": "save", "version": "0", **self.profile_fields}
        )
        self.assertEqual(response.status_code, 302)
        self.profile = SupplierProfile.objects.get()
        self.detail = f"/en/relations/{self.profile.pk}/"

    def member(self, name, role):
        return Membership.objects.create(
            user=User.objects.create_user(username=name, email=f"{name}@example.invalid"),
            organization=Organization.objects.create(
                name=name, kind=role if role in ("client", "supplier") else "staff"
            ),
            role=role,
        )

    def login(self, member):
        self.client.force_login(member.user)

    def post(self, url, command, expected=302, **data):
        self.profile.refresh_from_db()
        data.setdefault("version", self.profile.version)
        response = self.client.post(url, {"action": command, **data})
        self.assertEqual(response.status_code, expected)
        self.profile.refresh_from_db()
        return response

    def upload(self, expected=302, file=None):
        self.post(
            self.home,
            "submit",
            expected,
            confirmed="on",
            description="School delivery",
            file=file or SimpleUploadedFile("file.txt", b"Private certificate", "text/plain"),
        )

    def claim(self):
        self.login(self.verifier)
        self.post(self.detail, "claim")

    def decide(self, decision, reason="Scope confirmed against documents", expected=302):
        return self.post(
            self.detail, "decide", expected, decision=decision, reason=reason, checked="on"
        )

    def test_t04_reject_resubmit_verify_and_suspend(self):
        self.assertEqual(self.profile.status, "registered")
        self.assertContains(self.client.get("/en/relations/"), "Networking equipment")
        self.upload()
        self.assertEqual(self.profile.status, "submitted")
        self.post(self.home, "save", 403, **self.profile_fields)
        self.claim()
        self.assertEqual(self.profile.status, "reviewing")
        self.assertContains(self.client.get(self.detail), "School delivery")
        self.decide("verified", "", 400)
        self.assertEqual(self.profile.status, "reviewing")
        self.decide("rejected", "Scope missing")
        self.login(self.vendor)
        self.assertContains(self.client.get(self.home), "Scope missing")
        self.post(self.home, "save", **{**self.profile_fields, "scope": "New scope"})
        self.upload()
        self.claim()
        self.decide("verified")
        self.assertEqual(self.profile.status, "verified")
        self.assertEqual(self.profile.history.first().evidence, Evidence.objects.first())
        self.assertEqual(
            self.profile.history.last().evidence.snapshot["scope"], self.profile_fields["scope"]
        )
        self.assertEqual(self.profile.history.first().evidence.snapshot["scope"], "New scope")
        self.assertEqual(self.decide("suspended").status_code, 302)
        self.assertEqual(self.profile.status, "suspended")
        self.assertEqual(
            list(Review.objects.order_by("id").values_list("status", flat=True)),
            [
                "submitted",
                "reviewing",
                "rejected",
                "submitted",
                "reviewing",
                "verified",
                "suspended",
            ],
        )
        self.assertEqual(Delivery.objects.filter(membership=self.vendor, channel="app").count(), 7)
        self.assertFalse(Delivery.objects.filter(membership=self.other).exists())
        self.assertTrue(AuditEvent.objects.filter(action="supplier_suspended").exists())

    def test_organization_and_file_scope_revocation_and_assignment_recovery(self):
        self.upload()
        url = Document.objects.get().download_url("en")
        self.assertEqual(self.client.get(url).content, b"Private certificate")
        self.login(self.other)
        self.assertNotContains(self.client.get(self.home), "School delivery")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.detail).status_code, 403)
        self.login(self.verifier)
        self.assertNotContains(self.client.get(self.detail), "School delivery")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.decide("verified", expected=403)
        self.post(self.detail, "claim")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.login(self.deputy)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.detail).status_code, 403)
        self.login(self.verifier)
        self.verifier.active = False
        self.verifier.save()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.login(self.deputy)
        self.post(self.detail, "claim")
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_past_supplier_member_cannot_review_even_with_new_staff_grant(self):
        self.upload()
        Membership.objects.create(
            user=self.verifier.user,
            organization=self.vendor.organization,
            role="supplier",
            active=False,
        )
        self.login(self.verifier)
        self.assertNotContains(self.client.get(self.home), "vendor")
        self.post(self.detail, "claim", 404)

    def test_verified_directory_filters_and_profile_revision(self):
        self.upload()
        self.login(self.officer)
        self.assertNotContains(self.client.get(self.home), "vendor@example.invalid")
        self.claim()
        self.decide("verified")
        self.login(self.officer)
        for country in ("SN", "KE"):
            response = self.client.get(self.home, {"country": country, "capability": "F04"})
            self.assertContains(response, "vendor@example.invalid", count=1)
            self.assertNotContains(response, "School delivery")
        self.assertNotContains(
            self.client.get(self.home, {"country": "ZA"}), "vendor@example.invalid"
        )
        self.assertEqual(
            self.client.get(Document.objects.get().download_url("en")).status_code, 404
        )
        self.login(self.vendor)
        self.post(self.home, "revise", 403)
        self.post(self.home, "revise", confirm="on")
        self.assertEqual(self.profile.status, "registered")
        self.assertIsNone(self.profile.reviewer_id)

    def test_internal_followups_and_completion(self):
        self.upload()
        self.claim()
        self.post(self.detail, "followup", due="2025-01-01", task_action="Internal review")
        task = FollowUp.objects.get()
        self.assertEqual(task.action, "Internal review")
        self.assertContains(self.client.get(self.detail), "Overdue")
        self.post(self.detail, "complete", task=task.pk, outcome="Call completed")
        self.assertContains(self.client.get(self.detail), "Call completed")
        self.post(self.detail, "complete", 404, task=task.pk, outcome="Overwrite")
        self.login(self.vendor)
        response = self.client.get(self.home)
        self.assertNotContains(response, "Internal review")
        self.assertNotContains(response, "Call completed")

    @patch.dict("os.environ", {"APA_CLAMDSCAN": ""})
    def test_invalid_and_quarantined_documents_never_start_review(self):
        self.upload(400, SimpleUploadedFile("bad.txt", b"\xff\xfe", "text/plain"))
        self.assertFalse(Evidence.objects.exists())
        self.upload(file=SimpleUploadedFile("sample.pdf", b"%PDF-1.7\nlocal", "application/pdf"))
        doc = Document.objects.get()
        self.assertEqual(doc.status, "quarantined")
        self.assertEqual(self.client.get(doc.download_url("fr")).status_code, 404)
        self.assertEqual(self.profile.status, "registered")
        self.assertFalse(self.profile.history.exists())
        self.assertContains(self.client.get(self.home), "En quarantaine")

    def test_cannot_self_verify_or_replay_stale_form(self):
        self.post(self.home, "save", 409, version=0, **self.profile_fields)
        self.post(self.home, "save", status="verified", **self.profile_fields)
        self.assertEqual(self.profile.status, "registered")
        self.upload()
        self.post(self.detail, "claim", 403)
        self.claim()
        self.post(
            self.detail,
            "decide",
            409,
            version=1,
            decision="verified",
            reason="Evidence confirmed",
            checked="on",
        )
        self.assertEqual(self.profile.status, "reviewing")

    def test_interests_visible_only_to_owner_no_status_change(self):
        page = Page.objects.create(
            code="lab",
            kind="opportunities",
            name_en="Study",
            name_fr="Étude indépendante 99",
            slug_en="study",
            slug_fr="etude",
            active=True,
        )
        Interest.objects.create(page=page, organization=self.vendor.organization)
        self.assertContains(self.client.get(self.home), "Étude indépendante 99")
        self.assertEqual(self.profile.status, "registered")
        self.login(self.other)
        self.assertNotContains(self.client.get(self.home), "Étude indépendante 99")

    def test_company_details_and_document_batch_follow_organization_and_assignment(self):
        self.post(
            self.home,
            "save",
            **self.profile_fields,
            registration_number="TEST-885",
            registered_address="Private registered site",
            manufacturing="Assembles network modules",
            manufacturing_countries=["ZA"],
            distribution="Regional distribution",
            experience="Prior technical installation",
        )
        self.assertContains(self.client.get(self.home), "Afrique du Sud")
        self.post(
            self.home,
            "submit",
            confirmed="on",
            description="Company documents",
            company_profile=SimpleUploadedFile("profile.txt", b"Company"),
            license=SimpleUploadedFile("license.txt", b"License"),
            certificate=SimpleUploadedFile("certificate.txt", b"Certificate"),
            certificate_scope="Switch maintenance",
            valid_until="2032-01-02",
        )
        evidence = Evidence.objects.get()
        self.assertEqual(evidence.snapshot["manufacturing_countries"], ["ZA"])
        self.assertEqual(evidence.snapshot["registration_number"], "TEST-885")
        self.assertEqual(evidence.snapshot["valid_until"], "2032-01-02")
        documents = Document.objects.for_object(evidence)
        self.assertSetEqual(
            set(documents.values_list("classification", flat=True)),
            {"license", "company_profile", "certificate"},
        )
        self.login(self.other)
        for doc in documents:
            self.assertEqual(self.client.get(doc.download_url("fr")).status_code, 404)
        self.login(self.verifier)
        self.assertNotContains(self.client.get(self.detail), "TEST-885")
        self.claim()
        response = self.client.get(self.detail)
        for text in (
            "TEST-885",
            "Private registered site",
            "Prior technical installation",
            "Switch maintenance",
            "2032-01-02",
        ):
            self.assertContains(response, text)
        for doc in documents:
            self.assertContains(response, doc.original_name)
            self.assertEqual(self.client.get(doc.download_url("fr")).status_code, 200)
        self.decide("verified")
        self.login(self.officer)
        page = self.client.get(self.home, {"manufacture": "ZA"})
        self.assertContains(page, "Assembles network modules")
        self.assertNotContains(page, "TEST-885")
        self.assertNotContains(page, "certificate.txt")
        self.assertNotContains(
            self.client.get(self.home, {"manufacture": "KE"}), "Assembles network modules"
        )
        self.login(self.vendor)
        self.post(self.home, "revise", confirm="on")
        self.post(self.home, "save", **self.profile_fields, registration_number="TEST-NEW")
        self.assertEqual(self.profile.evidence.get().snapshot["registration_number"], "TEST-885")

    @patch.dict("os.environ", {"APA_CLAMDSCAN": ""})
    def test_entire_batch_must_be_valid_and_cleared(self):
        payload = {"confirmed": "on", "description": "Certificate review"}
        self.post(self.home, "submit", 400, **payload)
        self.post(
            self.home,
            "submit",
            400,
            **payload,
            file=SimpleUploadedFile("test.txt", b"Ok"),
            certificate_scope="Missing",
        )
        self.post(
            self.home,
            "submit",
            400,
            **payload,
            company_profile=SimpleUploadedFile("profile.txt", b"Ok"),
            certificate=SimpleUploadedFile("bad.txt", b"\xff"),
        )
        self.assertFalse(Evidence.objects.exists())
        self.assertFalse(Document.objects.exists())
        self.post(
            self.home,
            "submit",
            **payload,
            company_profile=SimpleUploadedFile("unsubmitted.txt", b"draft"),
            certificate=SimpleUploadedFile("hold.pdf", b"%PDF-1.7\ntest", "application/pdf"),
        )
        self.assertEqual(self.profile.status, "registered")
        self.assertFalse(self.profile.history.exists())
        withheld = Document.objects.get(classification="company_profile")
        self.upload()
        self.claim()
        self.assertNotContains(self.client.get(self.detail), "unsubmitted.txt")
        self.assertEqual(self.client.get(withheld.download_url("en")).status_code, 404)
        Document.objects.filter(original_name="file.txt").update(status="quarantined")
        self.decide("verified", expected=403)
        self.assertEqual(self.profile.status, "reviewing")
