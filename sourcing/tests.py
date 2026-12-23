"""Exercise both the HTTP boundaries and the locked transitions used by them."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from time import sleep
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError, connections
from django.http import Http404
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from accounts.models import Membership, Organization
from cases.models import Case
from operations.models import AuditEvent, Delivery
from sitepages.models import Country
from suppliers.models import SupplierProfile

from . import services
from .models import RFQ, Evaluation, Line, Quote
from .permissions import document


def user(name, role, org=None):
    if org is None:
        org = Organization.objects.create(name=name, kind=role)
    actor = User.objects.create_user(name, email=f"{name}@example.test")
    return Membership.objects.create(user=actor, organization=org, role=role)


class Fixture:
    def setUp(self):
        admin = Organization.objects.create(name="Team", kind="staff")
        self.officer = user("intake", "officer", admin)
        self.approver = user("internal", "approver", admin)
        self.evaluator = user("technical", "evaluator", admin)
        self.owner = user("ministry", "client")
        country, _ = Country.objects.get_or_create(
            code="GN", defaults={"name_en": "Guinea", "name_fr": "Guinée"}
        )
        self.first = user("first", "supplier")
        self.second = user("second", "supplier")
        for member in (self.first, self.second):
            SupplierProfile.objects.create(
                organization=member.organization, registration_country=country, status="verified"
            )
        self.case = Case.objects.create(
            staff=admin,
            organization=self.owner.organization,
            status="active",
            reference="APA-EXAMPLE",
            officer=self.officer.user,
            evaluator=self.evaluator.user,
            approver=self.approver.user,
        )
        self.deadline = (timezone.now() + timedelta(hours=24)).replace(second=0, microsecond=0)
        self.opening = self.deadline + timedelta(hours=1)
        self.client.force_login(self.officer.user)
        self.compose = f"/fr/sourcing/case/{self.case.pk}/new/"
        self.payload = {
            "terms": "Switch installation",
            "criteria": "Warranty and total price",
            "closes": self.deadline.strftime("%Y-%m-%dT%H:%M"),
            "opens": self.opening.strftime("%Y-%m-%dT%H:%M"),
            "recipients": [self.first.organization_id, self.second.organization_id],
            "form-TOTAL_FORMS": 2,
            "form-INITIAL_FORMS": 0,
            "form-0-description": "Installation",
            "form-0-quantity": "1.250",
            "form-0-unit": "day",
            "form-1-description": "Switch",
            "form-1-quantity": "3",
            "form-1-unit": "box",
        }
        result = self.client.post(
            self.compose, {**self.payload, "attachment": SimpleUploadedFile("terms.txt", b"shared")}
        )
        self.assertEqual(
            result.status_code,
            302,
            getattr(result, "context", None) and result.context["form"].errors,
        )
        self.rfq = RFQ.objects.get()
        self.first_inv, self.second_inv = [
            self.rfq.invitations.get(supplier=m.organization) for m in (self.first, self.second)
        ]
        self.staff_url = f"/en/sourcing/rfq/{self.rfq.pk}/"

    def act(self, member, action, **kwargs):
        self.client.force_login(member.user)
        self.rfq.refresh_from_db()
        response = self.client.post(
            self.staff_url, {"action": action, "version": self.rfq.version, **kwargs}
        )
        self.assertEqual(response.status_code, 302)
        self.rfq.refresh_from_db()

    def issue(self):
        self.act(self.approver, "approve")
        self.act(self.officer, "issue")
        self.first_inv.refresh_from_db()
        self.second_inv.refresh_from_db()

    def save(self, member, inv, currency="USD", filename="private.txt"):
        self.client.force_login(member.user)
        response = self.client.post(
            f"/fr/sourcing/invitation/{inv.pk}/",
            {
                "action": "save",
                "currency": currency,
                "tax": "including VAT",
                "freight": "DAP",
                "lead_days": 5,
                "notes": "confidential warranty",
                "version": inv.version,
                "attachment": SimpleUploadedFile(filename, b"confidential schedule"),
                **{f"price_{lot.pk}": "122.1575" for lot in self.rfq.lots.all()},
            },
        )
        self.assertEqual(response.status_code, 302)
        inv.refresh_from_db()

    def submit(self, member, inv):
        self.client.force_login(member.user)
        result = self.client.post(
            f"/fr/sourcing/invitation/{inv.pk}/",
            {"action": "submit", "version": inv.version},
            follow=True,
        )
        self.assertContains(result, "Offre reçue")


class SourcingTests(Fixture, TestCase):
    def test_t05_invitation_and_documents_are_scoped(self):
        url = f"/fr/sourcing/invitation/{self.first_inv.pk}/"
        self.client.force_login(self.first.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.issue()
        other = user("someone", "officer", self.case.staff)
        spec = document(self.rfq).download_url("fr")
        for outsider in [self.owner, self.second, other]:
            self.client.force_login(outsider.user)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(
                self.client.post(url, {"action": "submit", "version": "0"}).status_code, 404
            )
            self.assertEqual(self.client.get(self.staff_url).status_code, 404)
        self.assertEqual(self.client.get(spec).status_code, 404)
        self.client.force_login(self.first.user)
        self.assertEqual(self.client.get(spec).content, b"shared")
        self.assertContains(self.client.get("/fr/sourcing/"), "Switch installation")
        self.save(self.first, self.first_inv)
        SupplierProfile.objects.filter(organization=self.first.organization).update(
            status="suspended"
        )
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(spec).status_code, 404)
        with self.assertRaises(Http404):
            services.offer(self.first, self.first_inv, {"version": "1"}, submit=True)

    def test_t06_exclusive_deadline_idempotent_receipt_no_worker(self):
        self.issue()
        self.save(self.first, self.first_inv)
        self.save(self.second, self.second_inv)
        with patch(
            "sourcing.services.db_time", return_value=self.deadline - timedelta(milliseconds=1)
        ):
            original = services.offer(self.first, self.first_inv, {"version": "1"}, submit=True)
        for delta in (0, 1):
            with patch(
                "sourcing.services.db_time",
                return_value=self.deadline + timedelta(milliseconds=delta),
            ):
                retry = services.offer(self.first, self.first_inv, {"version": "1"}, submit=True)
                self.assertEqual(
                    (original.receipt, original.submitted), (retry.receipt, retry.submitted)
                )
                with self.assertRaises(ValidationError):
                    services.offer(self.second, self.second_inv, {"version": "1"}, submit=True)
                with self.assertRaises(ValidationError):
                    services.offer(self.first, self.first_inv, {"version": "0"}, submit=True)
        self.assertEqual(Quote.objects.count(), 1)
        self.assertEqual(Delivery.objects.filter(event="received", channel="app").count(), 1)

    def test_t07_t08_opening_return_resubmission_and_internal_decision(self):
        self.issue()
        self.save(self.first, self.first_inv)
        old = document(self.first_inv)
        self.save(self.first, self.first_inv, filename="revised.txt")
        self.submit(self.first, self.first_inv)
        self.save(self.second, self.second_inv, "XOF")
        self.submit(self.second, self.second_inv)
        doc = document(self.first_inv)
        for member in [self.officer, self.approver, self.evaluator]:
            self.client.force_login(member.user)
            self.assertEqual(self.client.get(doc.download_url("en")).status_code, 404)
            response = self.client.get(self.staff_url)
            for hidden in ("122.1575", "confidential warranty", "revised.txt", "USD", "XOF"):
                self.assertNotContains(response, hidden)
        with patch("sourcing.services.db_time", return_value=self.deadline):
            with self.assertRaises(ValidationError):
                services.transition(
                    self.evaluator, self.rfq, {"action": "open", "version": str(self.rfq.version)}
                )
        self.assertFalse(services.can_deliver(self.case))
        with patch("sourcing.services.db_time", return_value=self.opening):
            self.act(self.evaluator, "open")
        self.assertEqual(self.rfq.opened, self.opening)
        self.assertTrue(
            AuditEvent.objects.filter(action="rfq_open", actor=self.evaluator.user).exists()
        )
        self.assertEqual(self.client.get(old.download_url("en")).status_code, 404)
        self.assertEqual(self.client.get(doc.download_url("en")).content, b"confidential schedule")
        response = self.client.get(self.staff_url)
        for visible in ("confidential warranty", "122.1575", "USD", "XOF"):
            self.assertContains(response, visible)
        self.client.force_login(self.approver.user)
        self.assertEqual(self.client.get(doc.download_url("en")).status_code, 404)
        self.client.force_login(self.officer.user)
        self.assertNotContains(self.client.get(self.staff_url), "122.1575")
        proposal = self.first_inv.quote
        self.act(self.evaluator, "evaluate", proposal=proposal.receipt, reason="reported warranty")
        self.act(self.approver, "return", reason="more evidence")
        self.assertFalse(services.can_deliver(self.case))
        self.act(
            self.evaluator, "evaluate", proposal=proposal.receipt, reason="warranty evidence page 2"
        )
        self.act(self.approver, "accept", reason="review complete")
        self.assertTrue(services.can_deliver(self.case))
        self.assertEqual(
            list(Evaluation.objects.values_list("decision", flat=True)), ["accept", "return"]
        )
        self.assertEqual(Line.objects.count(), 4)
        self.assertEqual(proposal.total, Decimal("519.169375"))
        self.act(self.officer, "archive")
        self.client.force_login(self.first.user)
        response = self.client.get(f"/en/sourcing/invitation/{self.first_inv.pk}/")
        for hidden in ("XOF", "warranty evidence page 2", "archive", "review complete"):
            self.assertNotContains(response, hidden)

    def test_revision_withdraws_and_keeps_existing_receipts_sealed(self):
        self.issue()
        self.save(self.first, self.first_inv)
        self.submit(self.first, self.first_inv)
        self.client.force_login(self.officer.user)
        url = self.staff_url + "revise/"
        self.assertContains(self.client.get(url), "Switch installation")
        self.assertContains(self.client.get(url.replace("/en/", "/fr/")), "Supprimer")
        self.assertEqual(
            self.client.post(
                url, {**self.payload, "reason": "More time", "terms": "New terms"}
            ).status_code,
            302,
        )
        self.rfq.refresh_from_db()
        self.assertEqual(self.rfq.status, "superseded")
        self.assertEqual(self.rfq.replacement.revision, 2)
        self.assertEqual(self.rfq.replacement.status, "draft")
        self.assertEqual(self.rfq.terms, "Switch installation")
        self.assertEqual(Quote.objects.count(), 1)
        self.assertEqual(Delivery.objects.filter(event="superseded", channel="app").count(), 2)
        self.client.force_login(self.first.user)
        self.assertNotContains(self.client.get("/en/sourcing/"), "New terms")
        self.client.force_login(self.evaluator.user)
        self.assertNotContains(self.client.get(self.staff_url), "122.1575")
        self.assertFalse(services.can_deliver(self.case))

    def test_review_attachments_and_per_lot_origin(self):
        self.issue()
        self.client.force_login(self.first.user)
        invitation = self.first_inv
        url = f"/fr/sourcing/invitation/{invitation.pk}/"
        lots = list(self.rfq.lots.all())
        response = self.client.post(
            url,
            {
                "action": "save",
                "currency": "SZL",
                "tax": "VAT",
                "freight": "DAP",
                "lead_days": 2,
                "version": 0,
                **{f"price_{lot.pk}": "1.2500" for lot in lots},
                f"origin_{lots[0].pk}": "SN",
                f"manufacture_{lots[0].pk}": "KE",
            },
        )
        self.assertEqual(response.status_code, 302)
        invitation.refresh_from_db()
        self.assertContains(self.client.get(url), "Confirmer le dépôt")
        self.submit(self.first, invitation)
        line = Line.objects.get(lot=lots[0])
        self.assertEqual((line.origin_id, line.manufacture_id), ("SN", "KE"))
        self.assertEqual(
            Delivery.objects.filter(
                membership=self.officer, event=f"quote_received_{invitation.pk}"
            ).count(),
            2,
        )
        with patch("sourcing.services.db_time", return_value=self.opening):
            self.act(self.evaluator, "open")
        self.assertContains(self.client.get(self.staff_url), "Manufacture · KE")
        self.act(
            self.evaluator,
            "evaluate",
            reason="Documented",
            attachment=SimpleUploadedFile("analysis.txt", b"internal evidence"),
        )
        path = document(Evaluation.objects.get()).download_url("en")
        self.assertContains(self.client.get(self.staff_url), path)
        for actor in (self.first, self.second, self.owner, self.officer):
            self.client.force_login(actor.user)
            self.assertEqual(self.client.get(path).status_code, 404)
        self.client.force_login(self.approver.user)
        self.assertEqual(self.client.get(path).content, b"internal evidence")
        self.act(self.approver, "return", reason="Clarify")
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_new_conflict_stops_submission(self):
        self.issue()
        self.save(self.first, self.first_inv)
        Membership.objects.create(
            user=self.evaluator.user, organization=self.first.organization, role="supplier"
        )
        with self.assertRaises(ValidationError):
            services.offer(self.first, self.first_inv, {"version": "1"}, submit=True)
        self.assertFalse(Quote.objects.exists())


class ConcurrentOffers(Fixture, TransactionTestCase):
    def test_t06_racing_receipt_and_deadline(self):
        self.issue()
        self.save(self.first, self.first_inv)
        self.save(self.second, self.second_inv)
        barrier = Barrier(4)

        def submit(member, inv):
            barrier.wait(timeout=5)
            try:
                for attempt in range(100):
                    try:
                        return services.offer(member, inv, {"version": "1"}, submit=True).receipt
                    except ValidationError:
                        return None
                    except OperationalError as exc:
                        # In-memory SQLite uses shared-cache locks, ignoring busy_timeout.
                        if "database table is locked" not in str(exc) or attempt == 99:
                            raise
                        sleep(0.01)
            finally:
                connections.close_all()

        earlier = self.deadline - timedelta(milliseconds=1)
        later = self.deadline + timedelta(milliseconds=1)
        # Serialized database time reads simulate four simultaneous requests straddling close.
        with (
            patch("sourcing.services.db_time", side_effect=[earlier, self.deadline, later]),
            ThreadPoolExecutor(4) as pool,
        ):
            futures = [
                pool.submit(submit, member, inv)
                for member, inv in [(self.first, self.first_inv), (self.second, self.second_inv)]
                * 2
            ]
            results = [f.result() for f in futures]
        self.assertEqual(results.count(None), 2)
        self.assertEqual(set(results), {Quote.objects.get().receipt, None})
        self.assertEqual(Quote.objects.get().submitted, earlier)
