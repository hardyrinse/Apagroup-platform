"""Delivery invariants (T11), scoped reports (T12) and operational controls."""

import csv
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import Membership, Organization, Preference
from cases.models import Case
from sitepages.models import Inquiry
from sourcing.models import RFQ, Invitation
from suppliers.models import SupplierProfile

from .models import AuditEvent, Delivery, Policy
from .reports import safe
from .scheduler import schedule
from .services import audit, notify, process_one


def join(org, role):
    address = f"{role}@example.invalid"
    user = User.objects.create_user(username=address, email=address)
    return Membership.objects.create(organization=org, user=user, role=role)


def run_worker():
    call_command("process_jobs", stdout=StringIO())


class OperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.now = timezone.now()
        cls.staff = Organization.objects.create(kind="staff", name="Team")
        cls.buyer = join(Organization.objects.create(kind="client", name="Client"), "client")
        cls.vendor = join(Organization.objects.create(kind="supplier", name="Supplier"), "supplier")
        cls.admin = join(cls.staff, "admin")
        cls.analyst = join(cls.staff, "analyst")
        cls.officer = join(cls.staff, "officer")
        cls.auditor = join(cls.staff, "auditor")
        cls.case = Case.objects.create(
            organization=cls.buyer.organization,
            status="active",
            reference="REQ-1",
            staff=cls.staff,
            officer=cls.officer.user,
            submitted_at=cls.now,
            country_id="CI",
            currency="XOF",
            description="sensitive requirements",
        )
        cls.supplier = SupplierProfile.objects.create(
            organization=cls.vendor.organization, status="verified", registration_country_id="CI"
        )
        cls.supplier.countries.set(["CI", "SN"])
        cls.supplier.capabilities.set(["F04", "F"])
        close = cls.now + timedelta(hours=3)
        cls.rfq = RFQ.objects.create(
            case=cls.case,
            closes=close,
            opens=close,
            status="open",
            creator=cls.officer.user,
            issued=cls.now,
        )
        cls.invite = Invitation.objects.create(
            supplier=cls.vendor.organization, rfq=cls.rfq, issued=cls.now, draft={"price": "secret"}
        )

    def receipt(self):
        notify(self.buyer.user, "sent", self.case, "Request saved", "Demande enregistrée")

    def test_atomic_dedup_locale_and_read(self):
        with self.assertRaises(ValueError), transaction.atomic():
            self.receipt()
            raise ValueError()
        self.assertEqual(Delivery.objects.count(), 0)
        self.receipt()
        self.receipt()
        notify(self.vendor.user, "sent", self.case, "Not authorized", "Interdit")
        self.assertEqual(Delivery.objects.count(), 2)
        Preference.objects.create(user=self.buyer.user, locale="fr")
        self.assertTrue(process_one())
        self.assertTrue(process_one())
        self.assertFalse(process_one())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Demande enregistrée", mail.outbox[0].body)
        self.assertNotIn("sensitive", mail.outbox[0].body)
        self.assertFalse(mail.outbox[0].attachments)
        self.client.force_login(self.buyer.user)
        self.assertContains(self.client.get("/en/operations/"), "Request saved")
        pk = Delivery.objects.get(channel="app").pk
        self.assertEqual(self.client.post("/fr/operations/", {"read": pk}).status_code, 302)
        self.assertTrue(Delivery.objects.get(pk=pk).read)
        self.client.force_login(self.vendor.user)
        self.assertNotContains(self.client.get("/fr/operations/"), "Demande enregistrée")
        self.assertEqual(self.client.post("/fr/operations/", {"read": pk}).status_code, 404)

    def test_revoke_before_dispatch(self):
        self.receipt()
        self.buyer.active = False
        self.buyer.save()
        while process_one():
            pass
        self.assertEqual(Delivery.objects.filter(state="cancelled").count(), 2)
        self.assertFalse(mail.outbox)

    def test_fail_retry_replay(self):
        self.receipt()
        with patch("operations.services.send", side_effect=OSError("sensitive failure")):
            self.assertTrue(process_one())  # app
            for _ in range(3):
                Delivery.objects.filter(state="pending").update(due=timezone.now())
                self.assertTrue(process_one())
                self.assertFalse(process_one())
        failed = Delivery.objects.get(state="failed")
        self.assertEqual(failed.attempts, 3)
        self.client.force_login(self.buyer.user)
        url = "/en/operations/system/"
        self.assertEqual(self.client.post(url, {"replay": failed.pk}).status_code, 403)
        self.client.force_login(self.admin.user)
        self.assertNotContains(self.client.get(url), "Request saved")
        self.assertEqual(self.client.post(url, {"replay": failed.pk}).status_code, 302)
        self.assertEqual(self.client.post(url, {"replay": failed.pk}).status_code, 404)
        self.assertTrue(process_one())
        self.assertFalse(process_one())
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(AuditEvent.objects.filter(action="replay_delivery").exists())

    def test_deadline_recomputed_preference_checked_no_duplicate(self):
        schedule()
        schedule()
        self.assertEqual(Delivery.objects.count(), 2)
        close = self.now + timedelta(hours=8)
        RFQ.objects.update(closes=close, opens=close)
        Preference.objects.create(user=self.vendor.user, email=False)
        run_worker()
        run_worker()
        self.assertEqual(Delivery.objects.count(), 4)
        self.assertEqual(Delivery.objects.filter(state="cancelled").count(), 3)
        self.assertEqual(Delivery.objects.get(state="sent").channel, "app")
        self.assertFalse(mail.outbox)
        self.client.force_login(self.vendor.user)
        url = "/en/operations/"
        self.assertContains(self.client.get(url), "deadline is approaching")
        self.assertContains(self.client.get(url), f"/en/sourcing/invitation/{self.invite.pk}/")
        notify(self.vendor.user, "invited", self.invite, "New invitation", "Nouvelle invitation")
        RFQ.objects.update(status="superseded")
        run_worker()
        self.assertEqual(Delivery.objects.filter(event="invited", state="cancelled").count(), 2)
        self.assertNotContains(self.client.get(url), "deadline is approaching")

    def test_overdue_and_daily_reports(self):
        owner = join(self.staff, "business")
        yesterday = self.now.date() - timedelta(days=1)
        Case.objects.update(due_date=yesterday)
        Inquiry.objects.create(
            kind="contact", owner=owner.user, owner_grant=owner, due_date=yesterday, lang="fr"
        )
        Policy.objects.create(pk=1, daily_summary=True)
        schedule()
        Inquiry.objects.update(status="closed")
        run_worker()
        run_worker()
        self.assertEqual(Delivery.objects.filter(state="cancelled", membership=owner).count(), 2)
        self.assertEqual(Delivery.objects.filter(state="sent", membership=self.officer).count(), 2)
        self.assertEqual(Delivery.objects.filter(state="sent", membership=self.analyst).count(), 2)
        self.assertNotIn("secret", str([msg.body for msg in mail.outbox]))

    def test_controls_require_grant_and_revision(self):
        url = "/fr/operations/system/"
        self.client.force_login(self.admin.user)
        self.assertContains(self.client.get(url), "Paramètres système")
        data = {
            "mail": "on",
            "version": "1",
            "lead_hours": "12",
            "reminder_en": "Coming up",
            "reminder_fr": "À venir",
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.post(url, data), "Rechargez")
        self.assertEqual(Policy.objects.get().version, 2)
        run_worker()
        self.assertIn("Coming up", mail.outbox[0].body)
        audit(self.admin.user, "policy_changed", self.admin, "hidden detail")
        self.assertEqual(self.client.get("/fr/operations/audit/").status_code, 403)
        self.client.force_login(self.auditor.user)
        response = self.client.get("/fr/operations/audit/?action=policy_changed")
        self.assertContains(response, "policy_changed")
        self.assertNotContains(response, "hidden detail")

    def test_export_metadata_scope_and_revocation(self):
        Case.objects.create(
            organization=self.buyer.organization,
            status="submitted",
            reference="OUT-1",
            staff=Organization.objects.create(kind="staff", name="Other team"),
            submitted_at=self.now,
            country_id="CI",
        )
        self.client.force_login(self.analyst.user)
        url = "/en/operations/reports/"
        filters = {
            "start": self.now.date(),
            "end": self.now.date(),
            "country": "CI",
            "industry": "digital",
        }
        response = self.client.get(url, filters)
        self.assertContains(response, "REQ-1")
        self.assertNotContains(response, "OUT-1")
        self.assertNotContains(response, "sensitive")
        stats = dict(response.context["stats"])
        self.assertEqual(stats["Requests"], 1)
        self.assertEqual(stats["Suppliers"], 1)
        self.assertEqual(stats["Clients"], 1)
        self.assertEqual(stats["Consultations awaiting opening"], 1)
        response = self.client.get(url, {**filters, "format": "csv"})
        data = list(csv.reader(StringIO(response.content.decode())))
        self.assertIn(["Requests", "1"], data)
        self.assertIn(["Suppliers", "1"], data)
        self.assertEqual(data[-1][0], "REQ-1")
        self.assertEqual(data[-1][5], "XOF")
        self.assertEqual(sum(row[0] == "Operating country" for row in data), 2)
        self.assertIn(["Supplier industry", "digital", "Technology and communications", "1"], data)
        self.assertNotIn("sensitive", str(data))
        self.assertContains(
            self.client.get("/fr/operations/reports/?status=closed"),
            "Aucune demande correspondante",
        )
        self.assertEqual(self.client.get(url, {"start": "invalid"}).status_code, 400)
        self.analyst.active = False
        self.analyst.save()
        self.assertEqual(self.client.get(url, {"format": "csv"}).status_code, 403)
        self.client.force_login(self.admin.user)
        self.assertEqual(self.client.get(url, {"format": "csv"}).status_code, 403)

    def test_spreadsheet_formulas(self):
        for raw in ("=1+1", "  -1", "\tfoo", "\ntext", "@ABC", "＋2", " +1"):
            self.assertTrue(safe(raw).startswith("'"))
        self.assertEqual(safe("CI"), "CI")

    def test_inquiry_remains_bound_to_the_assigned_membership(self):
        owner = join(self.staff, "business")
        other = Membership.objects.create(
            user=owner.user,
            organization=Organization.objects.create(kind="staff", name="Elsewhere"),
            role="business",
        )
        inquiry = Inquiry.objects.create(
            kind="contact", owner=owner.user, owner_grant=owner, lang="en"
        )
        notify(owner.user, "new", inquiry, "Inquiry", "Demande")
        self.assertEqual(Delivery.objects.filter(membership=owner).count(), 2)
        self.assertFalse(Delivery.objects.filter(membership=other).exists())
        inquiry.owner_grant = other
        inquiry.save()
        run_worker()
        self.assertEqual(Delivery.objects.filter(membership=owner, state="cancelled").count(), 2)

    def test_daily_summary_by_team_and_utc_day(self):
        from sourcing.models import Quote

        from .models import DailySummary

        yesterday = self.now - timedelta(days=1)
        Case.objects.filter(pk=self.case.pk).update(submitted_at=yesterday)
        Case.objects.create(
            organization=self.buyer.organization,
            staff=Organization.objects.create(kind="staff", name="Other"),
            submitted_at=yesterday,
            status="submitted",
            reference="REQ-OTHER",
        )
        RFQ.objects.filter(pk=self.rfq.pk).update(issued=yesterday)
        Quote.objects.create(
            invitation=self.invite,
            author=self.vendor.user,
            draft_version=1,
            submitted=yesterday,
            currency="USD",
            tax="secret",
            freight="sensitive",
            lead_days=1,
        )
        Policy.objects.create(pk=1, daily_summary=True)
        schedule()
        schedule()
        snapshot = DailySummary.objects.get()
        self.assertEqual(snapshot.team, self.staff)
        self.assertEqual(snapshot.day, yesterday.date())
        self.assertEqual(
            (snapshot.requests, snapshot.consultations, snapshot.received, snapshot.completed),
            (1, 1, 1, 0),
        )
        self.client.force_login(self.analyst.user)
        resp = self.client.get("/fr/operations/reports/")
        self.assertContains(resp, "Derniers rapports quotidiens")
        self.assertNotContains(resp, "secret")
        self.assertNotContains(resp, "REQ-OTHER")
        self.assertNotContains(resp, "sensitive")
        self.assertEqual(Delivery.objects.filter(membership=self.analyst).count(), 2)

    def test_admin_batch_rescan_checks_digest_scope_and_revocation(self):
        import os

        from django.core.files.uploadedfile import SimpleUploadedFile

        from core.files import attach
        from core.models import Document

        url = "/en/operations/system/"

        def quarantine(label):
            file = SimpleUploadedFile(label, b"%PDF-1.5", content_type="application/pdf")
            return attach(self.buyer.user, self.case, file, "specification")

        with patch.dict(os.environ, {"APA_CLAMDSCAN": ""}):
            clean = quarantine("PrivateRecord.pdf")
            damaged = quarantine("PrivateRecord.pdf")
            Document.objects.filter(pk=damaged.pk).update(data=b"changed")
            self.client.force_login(self.admin.user)
            self.assertEqual(self.client.post(url, {"rescan": 1}).status_code, 404)
        with (
            patch.dict(os.environ, {"APA_CLAMDSCAN": "clamdscan"}),
            patch("core.files.scan", return_value="cleared") as scanner,
        ):
            response = self.client.get(url)
            self.assertNotContains(response, "PrivateRecord")
            self.assertEqual(response.context["access"], {"users": 6, "clients": 1, "suppliers": 1})
            self.client.force_login(self.buyer.user)
            self.assertEqual(self.client.post(url, {"rescan": 1}).status_code, 403)
            self.client.force_login(self.admin.user)
            self.assertEqual(self.client.post(url, {"rescan": 1}).status_code, 302)
            self.assertEqual(self.client.post(url, {"rescan": 1}).status_code, 404)
            run_worker()
            scanner.assert_called_once_with(b"%PDF-1.5", ".pdf")
            self.assertEqual(Document.objects.get(pk=clean.pk).status, "cleared")
            self.assertEqual(Document.objects.get(pk=damaged.pk).status, "quarantined")
            self.assertEqual(self.client.get(clean.download_url("en")).status_code, 404)
            self.assertEqual(self.client.post(url, {"rescan": 1}).status_code, 302)
            self.admin.active = False
            self.admin.save()
            run_worker()
            self.assertTrue(AuditEvent.objects.filter(action="rescan_cancelled").exists())

    def test_report_activity_filters_receipts_and_nested_capabilities(self):
        from sitepages.models import Taxon
        from sourcing.models import Quote

        item = Taxon.objects.create(
            code="F04item", parent_id="F04", kind="product", name_en="Switch", name_fr="Commutateur"
        )
        self.supplier.capabilities.set([item])
        Quote.objects.create(
            invitation=self.invite,
            author=self.vendor.user,
            draft_version=1,
            submitted=self.now,
            currency="USD",
            tax="private rule",
            freight="private route",
            lead_days=1,
        )
        RFQ.objects.create(
            case=self.case,
            creator=self.officer.user,
            issued=self.now - timedelta(days=1),
            closes=self.now,
            opens=self.now,
            status="superseded",
        )
        self.client.force_login(self.analyst.user)
        url = "/en/operations/reports/"
        for activity in ("pending", "active", "quoted"):
            response = self.client.get(url, {"activity": activity, "industry": "digital"})
            stats = dict(response.context["stats"])
            self.assertEqual(stats["Suppliers"], 1)
            self.assertEqual(stats["Quotations received"], 1)
            self.assertEqual(response.context["rows"][0][7:10], [0.0, 1, 1])
            self.assertNotContains(response, "private rule")
            self.assertNotContains(response, "private route")
        self.assertNotContains(self.client.get(url, {"activity": "complete"}), "REQ-1")
        RFQ.objects.all().update(status="superseded")
        self.assertNotContains(self.client.get(url, {"activity": "quoted"}), "REQ-1")

    def test_report_paging_keeps_query_count_constant(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.analyst.user)
        url = "/en/operations/reports/"
        # Warm middleware and template caches outside the measurements.
        self.client.get(url)
        with CaptureQueriesContext(connection) as baseline:
            self.client.get(url)
        Case.objects.bulk_create(
            [
                Case(
                    organization=self.buyer.organization,
                    staff=self.staff,
                    status="submitted",
                    reference=f"R-{number}",
                    submitted_at=self.now,
                )
                for number in range(150)
            ]
        )
        with CaptureQueriesContext(connection) as measured:
            response = self.client.get(url, {"page": 2})
        self.assertEqual(response.context["page"].paginator.count, 151)
        self.assertEqual(len(response.context["rows"]), 25)
        self.assertLessEqual(len(measured), len(baseline) + 1)
