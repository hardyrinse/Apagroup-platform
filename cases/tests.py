from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from accounts.models import Membership, Organization
from core.models import Document
from operations.models import Delivery

from .models import Case, Event, Workflow

TODAY = timezone.localdate()
FUTURE = (TODAY + timedelta(days=30)).isoformat()
SPEC = {
    "description": "Commutateurs réseau",
    "category": "F04",
    "country": "KE",
    "quantity": 4,
    "unit": "pièce",
    "destination": "Nairobi",
    "due_date": FUTURE,
    "budget": "1200.75",
    "currency": "KES",
}


def account(name, role, org=None):
    user = User.objects.create_user(name, email=f"{name}@example.invalid")
    org = org or Organization.objects.create(name=name, kind=role)
    return Membership.objects.create(user=user, role=role, organization=org)


def upload(body=b"24 ports"):
    return SimpleUploadedFile("switch.txt", body, content_type="text/plain")


class Requests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = account("client", "client")
        cls.outsider = account("other", "client")
        cls.staff = Organization.objects.create(name="APA", kind="staff")
        cls.officer = account("procurement", "officer", cls.staff)
        cls.admin = account("admin", "admin", cls.staff)
        cls.evaluator = account("evaluator", "evaluator", cls.staff)
        cls.approver = account("approver", "approver", cls.staff)

    def start(self, **kwargs):
        self.client.force_login(self.owner.user)
        resp = self.client.post("/fr/cases/new/", SPEC | kwargs)
        self.case = Case.objects.get()
        self.path = f"/en/cases/{self.case.pk}/"
        self.assertRedirects(resp, self.path.replace("/en/", "/fr/"))

    def act(self, action, expected=302, **kwargs):
        response = self.client.post(
            self.path, {"action": action, "version": self.case.version} | kwargs
        )
        self.assertEqual(response.status_code, expected)
        self.case.refresh_from_db()
        return response

    def intake(self):
        self.start()
        self.act("submit", confirm="on")
        self.client.force_login(self.officer.user)
        self.act("review")
        self.assertContains(self.client.get(self.path), "Assign the case")

    def test_bilingual_draft_confirmation_and_retry(self):
        self.client.force_login(self.owner.user)
        self.assertContains(self.client.get("/fr/cases/new/?category=F04"), 'value="F04" selected')
        self.start(upload=upload())
        self.assertContains(self.client.get(self.path), "Networking equipment")
        self.assertContains(self.client.get(self.path + "?edit=1"), SPEC["description"])
        self.act("line", description="Spare", quantity="1.25", unit="m")
        self.assertEqual(self.case.items.count(), 1)
        self.act("save", 409, version=1, **SPEC)
        self.act("submit", 422)
        version = self.case.version
        self.act("submit", confirm="on")
        reference = self.case.reference
        self.act("submit", confirm="on", version=version)
        self.assertEqual(self.case.reference, reference)
        self.assertEqual(Event.objects.filter(action="submit").count(), 1)
        self.assertEqual(Delivery.objects.filter(event__startswith="case_submit_").count(), 4)
        self.assertEqual(self.case.officer, self.officer.user)
        self.assertContains(self.client.get(self.path), reference)
        self.assertContains(self.client.get("/fr/cases/?status=submitted"), reference)
        self.assertEqual(self.case.category_id, "F04")
        self.assertEqual(self.case.description, SPEC["description"])
        self.assertEqual(self.case.items.get().unit, "m")

    def test_private_scope_and_file_history(self):
        self.start(upload=upload())
        self.client.force_login(self.officer.user)
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.client.force_login(self.owner.user)
        self.act("save", **SPEC, upload=upload(b"48 ports"))
        self.act("submit", confirm="on")
        self.act("message", text="client details")
        self.act("save", 403, **SPEC)
        self.act("assign", 403, kind="advisory", officer=self.officer.pk)
        self.act("file", 422, upload=upload(b"PK\x03\x04"))
        self.assertFalse(Event.objects.filter(action="file").exists())
        docs = Document.objects.for_object(self.case)
        self.assertEqual(list(docs.values_list("version", flat=True)), [2, 1])
        url = docs.first().download_url("en")
        self.assertEqual(self.client.get(url).content, b"48 ports")
        for actor in (self.outsider, account("staff2", "officer", self.staff)):
            self.client.force_login(actor.user)
            self.assertEqual(self.client.get(self.path).status_code, 404)
            self.assertNotContains(self.client.get("/en/cases/"), self.case.reference)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.act("message", 404, text="not allowed")
        self.client.force_login(self.admin.user)
        self.assertEqual(self.client.get(self.path).status_code, 403)
        self.client.force_login(self.officer.user)
        self.assertEqual(self.client.get(url).content, b"48 ports")
        old = docs.last().download_url("en")
        self.assertNotContains(self.client.get(self.path), old)
        self.assertEqual(self.client.get(old).status_code, 404)
        self.officer.active = False
        self.officer.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_advisory_case_and_workflow_versions(self):
        self.client.force_login(self.admin.user)
        url = "/fr/cases/workflows/"
        self.assertRedirects(
            self.client.post(
                url, {"kind": "advisory", "require_plan": "on", "require_feedback": "on"}
            ),
            url,
        )
        initial = Workflow.objects.get()
        self.intake()
        self.act("clarify", text="Power?")
        self.client.force_login(self.owner.user)
        self.act("reply", text="USB")
        self.client.force_login(self.officer.user)
        self.act("assign", kind="advisory", officer=self.officer.pk)
        self.assertEqual(self.case.workflow, initial)
        self.client.force_login(self.admin.user)
        self.assertRedirects(self.client.post(url, {"kind": "advisory"}), url)
        self.client.force_login(self.officer.user)
        self.act("start")
        self.assertContains(self.client.get(self.path), "Milestones")
        self.act("note", text="private note", release="on")
        self.act("complete", 422, text="work done")
        self.act("plan", date=FUTURE, text="private plan")
        self.act("exception", date=TODAY, text="weather delay", release="on")
        self.act("file", upload=upload(b"Guidance"))
        self.act("complete", text="work done")
        self.act("close", 422)
        self.client.force_login(self.owner.user)
        page = self.client.get(self.path)
        self.assertNotContains(page, "private plan")
        self.assertNotContains(page, "private note")
        self.assertContains(page, "weather delay")
        self.assertContains(page, "work done")
        self.act("feedback", text="helpful")
        self.client.force_login(self.officer.user)
        self.act("close")
        self.assertEqual(self.case.status, "closed")
        self.act("message", 403, text="too late")
        self.assertEqual(self.case.workflow, initial)

    def test_invalid_draft_then_correction_and_cancellation(self):
        self.client.force_login(self.owner.user)
        page = self.client.post("/fr/cases/new/", SPEC | {"currency": ""})
        self.assertContains(page, "Sélectionnez la devise", status_code=422)
        self.assertFalse(Case.objects.exists())
        self.start(description="")
        self.act("submit", 422, confirm="on")
        self.act("save", **SPEC)
        self.act("submit", confirm="on")
        self.act("cancel", 422)
        self.act("cancel", text="duplicate")
        self.assertEqual(self.case.status, "cancelled")

    def test_unassigned_intake_and_sourcing_protections(self):
        self.officer.active = False
        self.officer.save()
        self.start()
        self.act("submit", confirm="on")
        self.assertIsNone(self.case.officer)
        self.officer.active = True
        self.officer.save()
        self.client.force_login(self.officer.user)
        self.assertNotContains(self.client.get("/en/cases/"), SPEC["description"])
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertRedirects(self.client.post("/en/cases/", {"claim": self.case.pk}), self.path)
        self.case.refresh_from_db()
        self.act("review")
        self.act(
            "assign",
            422,
            kind="sourcing",
            officer=self.officer.pk,
            evaluator=self.approver.pk,
            approver=self.evaluator.pk,
        )
        self.act(
            "assign",
            kind="sourcing",
            officer=self.officer.pk,
            evaluator=self.evaluator.pk,
            approver=self.approver.pk,
        )
        self.act("start")
        self.assertContains(self.client.get(self.path), f"/en/sourcing/case/{self.case.pk}/")
        self.act("delivery", 422, date=TODAY, text="too early")
        self.act("instruction", 422, text="too early")
        self.act("complete", 422, text="too early")
        self.assertEqual(self.case.status, "active")

    def test_optional_place_bound_to_delivery_country_and_distinct_assignment(self):
        from sitepages.models import Place

        self.client.force_login(self.owner.user)
        area = Place.objects.create(
            country_id="KE", kind="county", name_en="County", name_fr="Comté"
        )
        place = Place.objects.create(
            country_id="KE", kind="city", parent=area, name_en="Example", name_fr="Exemple"
        )
        self.assertContains(self.client.get("/fr/cases/new/"), "Comté / Exemple")
        bad = self.client.post("/en/cases/new/", SPEC | {"country": "GH", "place": place.pk})
        self.assertContains(bad, "within the delivery country", status_code=422)
        self.assertFalse(Case.objects.exists())
        self.start(place=place.pk)
        self.act("submit", confirm="on")
        self.client.force_login(self.officer.user)
        self.act("review")
        self.act("assign", kind="advisory", officer=self.officer.pk, assignment_country="SN")
        self.assertEqual(self.case.assignment_country_id, "SN")
        self.assertEqual(self.case.country_id, "KE")
        self.assertEqual(self.case.place, place)

    def test_quarantine_replacement_preserves_versions(self):
        self.start(
            upload=SimpleUploadedFile(
                "quarantined.pdf", b"%PDF-1.4", content_type="application/pdf"
            )
        )
        self.act("submit", 422, confirm="on")
        old = Document.objects.for_object(self.case).get()
        self.assertEqual(old.status, "quarantined")
        self.assertEqual(self.client.get(old.download_url("en")).status_code, 404)
        self.act("save", **SPEC, upload=upload())
        self.act("submit", confirm="on")
        self.assertEqual(Document.objects.for_object(self.case).count(), 2)
        self.assertEqual(self.client.get(old.download_url("en")).status_code, 404)

    def test_milestone_attachments_obey_release_and_role(self):
        self.intake()
        self.act("assign", kind="advisory", officer=self.officer.pk)
        self.act("start")
        self.act("instruction", text="Internal reference", upload=upload(b"private"))
        self.act(
            "delivery",
            text="Delivery complete",
            date=TODAY,
            release="on",
            upload=upload(b"public to client"),
        )
        private = (
            Document.objects.for_object(Event.objects.get(action="instruction"))
            .get()
            .download_url("en")
        )
        shared = (
            Document.objects.for_object(Event.objects.get(action="delivery"))
            .get()
            .download_url("fr")
        )
        self.assertEqual(self.client.get(private).content, b"private")
        self.client.force_login(self.owner.user)
        self.assertEqual(self.client.get(private).status_code, 404)
        self.assertNotContains(self.client.get(self.path), private)
        self.assertEqual(self.client.get(shared).content, b"public to client")
        self.client.force_login(self.outsider.user)
        self.assertEqual(self.client.get(shared).status_code, 404)

    def test_add_areas_rejects_duplicates_country_mismatch_and_non_admins(self):
        from sitepages.models import Place

        url = "/fr/cases/areas/"
        region = {"country": "KE", "name_en": "Example", "name_fr": "Exemple", "kind": "county"}
        self.client.force_login(self.officer.user)
        self.assertEqual(self.client.post(url, region).status_code, 403)
        self.client.force_login(self.admin.user)
        self.assertRedirects(self.client.post(url, region), url + "?country=KE")
        self.assertEqual(self.client.post(url, region).status_code, 422)
        county = Place.objects.get()
        city = {"name_en": "City", "name_fr": "Ville", "kind": "city", "parent": county.pk}
        self.assertEqual(self.client.post(url, city | {"country": "UG"}).status_code, 422)
        self.assertRedirects(self.client.post(url, city | {"country": "KE"}), url + "?country=KE")
        self.assertContains(self.client.get(url), "Exemple / Ville")
