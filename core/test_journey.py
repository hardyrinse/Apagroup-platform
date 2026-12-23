"""Exercise the handoffs between portals via independent CSRF-enforcing sessions."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from accounts.models import Membership, Organization, Preference
from cases.models import Case
from core.models import Document
from operations.models import AuditEvent, Delivery
from sitepages.models import Taxon
from sourcing.models import RFQ, Quote
from suppliers.models import SupplierProfile


def attachment(name, content):
    return SimpleUploadedFile(name + ".txt", content, content_type="text/plain")


class ProcurementJourney(TestCase):
    """Only identity fixtures are pre-created. All procurement writes go through forms."""

    def test_english_after_french_intake(self):
        self.journey("en", "fr")

    def test_french_after_english_intake(self):
        self.journey("fr", "en")

    def login(self, role, name=None, staff=None):
        name = name or role
        user = User.objects.create_user(name, email=f"{name}@example.invalid")
        org = staff or Organization.objects.create(kind=role, name=name)
        member = Membership.objects.create(user=user, organization=org, role=role)
        Preference.objects.create(user=user, locale=self.lang)
        session = Client(enforce_csrf_checks=True)
        session.force_login(user)
        self.assertContains(session.get(f"/{self.lang}/portal/"), org.name)
        self.sessions[member] = session
        return member

    def post(self, member, path, action, *, expected=302, **fields):
        session = self.sessions[member]
        response = session.post(
            path,
            {"action": action, **fields},
            HTTP_X_CSRFTOKEN=session.cookies["csrftoken"].value,
        )
        self.assertEqual(response.status_code, expected, f"{member.role} {path} {action}")
        return response

    def verify(self, supplier):
        profile_url = f"/{self.lang}/relations/"
        self.post(
            supplier,
            profile_url,
            "save",
            version=0,
            contact="Operations",
            email=supplier.user.email,
            registration_country="SN",
            countries=["KE", "SN"],
            capabilities=["F04"],
            scope="Switch installation and maintenance",
        )
        profile = SupplierProfile.objects.get(organization=supplier.organization)
        self.assertEqual(profile.status, "registered")
        review_url = f"{profile_url}{profile.pk}/"
        self.post(
            supplier,
            profile_url,
            "submit",
            version=profile.version,
            confirmed="on",
            description="Test network references",
            file=attachment("evidence", b"Supplier reference"),
        )
        profile.refresh_from_db()
        self.assertEqual(profile.status, "submitted")
        self.post(self.verifier, review_url, "claim", version=profile.version)
        profile.refresh_from_db()
        self.assertEqual(profile.status, "reviewing")
        self.post(
            self.verifier,
            review_url,
            "decide",
            version=profile.version,
            checked="on",
            decision="verified",
            reason="Reviewed evidence for networking equipment",
        )
        profile.refresh_from_db()
        self.assertEqual(profile.status, "verified")
        self.assertEqual(profile.history.first().evidence.snapshot["scope"], profile.scope)

    def intake(self, initial):
        customer = self.sessions[self.customer]
        category = Taxon.objects.get(pk="F04")
        action = "demande" if initial == "fr" else "request"
        entry = f"/{initial}/{action}/?category=F04"
        self.assertContains(customer.get(category.url(initial)), entry)
        self.assertContains(customer.get(entry, follow=True), 'value="F04" selected')
        self.post(
            self.customer,
            f"/{initial}/cases/new/",
            "save",
            category="F04",
            description="Commutateurs réseau",
            country="KE",
            quantity=4,
            unit="pièce",
            destination="Nairobi",
            due_date=timezone.localdate() + timedelta(days=28),
            upload=attachment("private", b"Internal requirements"),
        )
        self.case = Case.objects.get(organization=self.customer.organization)
        self.case_url = f"/{self.lang}/cases/{self.case.pk}/"
        resume = customer.get(self.case_url)
        for text in [category.label(self.lang), "Commutateurs réseau", "private.txt"]:
            self.assertContains(resume, text)
        self.spec = Document.objects.for_object(self.case).get().download_url(self.lang)
        self.assertEqual(customer.get(self.spec).content, b"Internal requirements")
        self.assertEqual(self.sessions[self.officer].get(self.spec).status_code, 404)
        for _ in range(2):
            self.post(
                self.customer, self.case_url, "submit", version=self.case.version, confirm="on"
            )
        self.case.refresh_from_db()
        self.assertTrue(self.case.reference)
        self.assertEqual(self.case.events.filter(action="submit").count(), 1)
        self.assertEqual(self.case.officer, self.officer.user)
        self.assertEqual(
            self.sessions[self.officer].get(self.spec).content, b"Internal requirements"
        )
        self.case_action(self.officer, "review")
        self.case_action(
            self.officer,
            "assign",
            kind="sourcing",
            officer=self.officer.pk,
            evaluator=self.evaluator.pk,
            approver=self.approver.pk,
        )
        self.case_action(self.officer, "start")
        self.assertEqual(self.case.status, "active")

    def case_action(self, member, action, **fields):
        self.post(member, self.case_url, action, version=self.case.version, **fields)
        self.case.refresh_from_db()

    def rfq_action(self, member, action, **fields):
        self.post(member, self.rfq_url, action, version=self.rfq.version, **fields)
        self.rfq.refresh_from_db()

    def issue(self):
        closing = (timezone.now() + timedelta(hours=12)).replace(second=0, microsecond=0)
        self.post(
            self.officer,
            f"/{self.lang}/sourcing/case/{self.case.pk}/new/",
            "draft",
            terms="Switches with installation",
            criteria="Warranty and availability",
            recipients=[self.vendor.organization_id, self.alternate.organization_id],
            closes=closing.strftime("%Y-%m-%dT%H:%M"),
            opens=(closing + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            attachment=attachment("terms", b"Shared specification"),
            **{
                "form-TOTAL_FORMS": 1,
                "form-INITIAL_FORMS": 0,
                "form-0-description": "Switch",
                "form-0-quantity": 4,
                "form-0-unit": "piece",
            },
        )
        self.rfq = RFQ.objects.get(case=self.case)
        self.rfq_url = f"/{self.lang}/sourcing/rfq/{self.rfq.pk}/"
        self.rfq_action(self.approver, "approve")
        self.rfq_action(self.officer, "issue")
        self.assertEqual(self.rfq.status, "open")
        spec = Document.objects.for_object(self.rfq).get().download_url(self.lang)
        self.assertEqual(self.sessions[self.vendor].get(spec).content, b"Shared specification")
        for outsider in [self.customer, self.stranger, self.uninvited]:
            self.assertEqual(self.sessions[outsider].get(spec).status_code, 404)
            self.assertEqual(self.sessions[outsider].get(self.rfq_url).status_code, 404)

    def quote(self, supplier, currency):
        invitation = self.rfq.invitations.get(supplier=supplier.organization)
        url = f"/{self.lang}/sourcing/invitation/{invitation.pk}/"
        session = self.sessions[supplier]
        self.assertContains(session.get(url), "Switches with installation")
        self.assertEqual(session.get(self.spec).status_code, 404)
        for member in [self.vendor, self.alternate, self.customer, self.uninvited, self.stranger]:
            if member != supplier:
                self.assertEqual(self.sessions[member].get(url).status_code, 404)
        self.post(
            supplier,
            url,
            "save",
            version=invitation.version,
            currency=currency,
            tax="VAT included",
            freight="DAP",
            lead_days=5,
            notes="Sealed warranty",
            attachment=attachment("restricted", b"Sealed terms"),
            **{f"price_{self.rfq.lots.get().pk}": "145.125"},
        )
        invitation.refresh_from_db()
        with patch("sourcing.services.db_time", return_value=self.rfq.closes):
            self.post(supplier, url, "submit", version=invitation.version, expected=200)
        self.assertFalse(Quote.objects.filter(invitation=invitation).exists())
        self.post(supplier, url, "submit", version=invitation.version)
        quote = Quote.objects.get(invitation=invitation)
        self.assertEqual(quote.total, Decimal("580.5"))
        with patch("sourcing.services.db_time", return_value=self.rfq.opens):
            self.post(supplier, url, "submit", version=invitation.version)
        self.assertContains(session.get(url), str(quote.receipt))
        self.assertEqual(Quote.objects.get(invitation=invitation).submitted, quote.submitted)
        return quote

    def compare(self, proposal):
        doc = Document.objects.for_object(proposal.invitation).get().download_url(self.lang)
        for staff in [self.officer, self.approver, self.evaluator]:
            session = self.sessions[staff]
            self.assertEqual(session.get(doc).status_code, 404)
            sealed = session.get(self.rfq_url)
            for secret in ["Sealed warranty", "restricted.txt", "USD", "XOF"]:
                self.assertNotContains(sealed, secret)
        self.rfq_action(self.evaluator, "open", expected=200)
        self.assertIsNone(self.rfq.opened)
        with patch("sourcing.services.db_time", return_value=self.rfq.opens):
            self.rfq_action(self.evaluator, "open")
        self.assertTrue(
            AuditEvent.objects.filter(action="rfq_open", actor=self.evaluator.user).exists()
        )
        self.assertEqual(self.sessions[self.evaluator].get(doc).content, b"Sealed terms")
        opened = self.sessions[self.evaluator].get(self.rfq_url)
        for text in ["Sealed warranty", "USD", "XOF"]:
            self.assertContains(opened, text)
        self.rfq_action(
            self.evaluator, "evaluate", proposal=proposal.receipt, reason="Meets criteria"
        )
        self.rfq_action(self.approver, "return", reason="Document warranty terms")
        self.rfq_action(
            self.evaluator, "evaluate", proposal=proposal.receipt, reason="24 month coverage"
        )
        self.rfq_action(self.approver, "accept", reason="Evidence checked")
        self.assertEqual(self.rfq.status, "decided")
        self.assertEqual(self.rfq.evaluations.count(), 2)
        self.assertEqual(Quote.objects.filter(invitation__rfq=self.rfq).count(), 2)
        for outsider in (self.customer, self.stranger, self.uninvited, self.alternate):
            self.assertEqual(self.sessions[outsider].get(doc).status_code, 404)

    def deliver(self):
        today = timezone.localdate()
        # A recommendation is insufficient authority to record fulfilment.
        self.case_action(self.officer, "delivery", date=today, text="Premature", expected=422)
        self.case_action(self.officer, "instruction", text="Private instruction reference")
        self.case_action(self.officer, "plan", date=today, text="Internal schedule")
        self.case_action(
            self.officer, "delivery", date=today, text="Installed successfully", release="on"
        )
        self.case_action(self.officer, "complete", text="Handover recorded")
        self.case_action(self.customer, "feedback", text="Installation confirmed")
        self.case_action(self.officer, "close")
        self.assertEqual(self.case.status, "closed")
        page = self.sessions[self.customer].get(self.case_url)
        for text in [
            self.case.reference,
            "Installed successfully",
            "Handover recorded",
            "Installation confirmed",
        ]:
            self.assertContains(page, text)
        for hidden in [
            "Premature",
            "Private instruction reference",
            "Internal schedule",
            "24 month coverage",
            "USD",
            "XOF",
        ]:
            self.assertNotContains(page, hidden)
        outsider = self.sessions[self.stranger]
        self.assertNotContains(outsider.get(f"/{self.lang}/cases/"), self.case.reference)
        for path in [self.case_url, self.spec]:
            self.assertEqual(outsider.get(path).status_code, 404)

    def notifications(self):
        call_command("process_jobs", stdout=StringIO())
        sent = len(mail.outbox)
        self.assertGreater(sent, 0)
        call_command("process_jobs", stdout=StringIO())
        self.assertEqual(len(mail.outbox), sent)
        self.assertFalse(Delivery.objects.filter(membership=self.stranger).exists())
        self.assertFalse(
            Delivery.objects.filter(membership=self.uninvited)
            .exclude(resource="suppliers.supplierprofile")
            .exists()
        )
        for outsider in [self.uninvited, self.stranger]:
            session = self.sessions[outsider]
            self.assertEqual(
                session.get(f"/{self.lang}/operations/reports/?format=csv").status_code, 403
            )
            inbox = session.get(f"/{self.lang}/operations/")
            self.assertNotContains(
                inbox,
                "Nouvelle invitation à soumissionner"
                if self.lang == "fr"
                else "New invitation to quote",
            )
            self.assertNotContains(inbox, "Dossier clôturé" if self.lang == "fr" else "Case closed")
        for message in mail.outbox:
            self.assertFalse(message.attachments)
            self.assertNotIn("Sealed warranty", message.body)
            self.assertNotIn("restricted.txt", message.body)
            self.assertTrue(message.body.endswith(f"/{self.lang}/operations/"))
        inbox = self.sessions[self.customer].get(f"/{self.lang}/operations/")
        self.assertContains(inbox, "Dossier clôturé" if self.lang == "fr" else "Case closed")
        self.assertNotContains(
            inbox, "Instruction enregistrée" if self.lang == "fr" else "Instruction recorded"
        )
        for channel in ["app", "email"]:
            jobs = Delivery.objects.filter(channel=channel, state="sent", locale=self.lang)
            self.assertEqual(
                jobs.filter(membership=self.customer, event__startswith="case_submit_").count(), 1
            )
            self.assertEqual(jobs.filter(membership=self.vendor, event="received").count(), 1)

    def journey(self, lang, initial):
        self.lang = lang
        self.sessions = {}
        staff = Organization.objects.create(name="APA Test", kind="staff")
        self.officer = self.login("officer", staff=staff)
        self.evaluator = self.login("evaluator", staff=staff)
        self.approver = self.login("approver", staff=staff)
        self.verifier = self.login("verifier", staff=staff)
        self.customer = self.login("client")
        self.stranger = self.login("client", "unrelated")
        self.vendor = self.login("supplier")
        self.alternate = self.login("supplier", "alternate")
        self.uninvited = self.login("supplier", "uninvited")
        self.intake(initial)
        self.verify(self.vendor)
        self.verify(self.alternate)
        # Verification must never grant access to a consultation without an invitation.
        self.verify(self.uninvited)
        self.issue()
        proposal = self.quote(self.vendor, "USD")
        self.quote(self.alternate, "XOF")
        self.compare(proposal)
        self.deliver()
        self.notifications()
