from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from accounts.models import Membership, Organization
from operations.models import AuditEvent, Delivery
from operations.services import current

from .models import Inquiry


def member(name, team, role="business"):
    user = User.objects.create_user(username=name, email=f"{name}@example.invalid")
    return Membership.objects.create(user=user, organization=team, role=role)


class IntakeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        team = Organization.objects.create(kind="staff", name="Team")
        cls.first = member("first", team)
        cls.second = member("second", team)
        cls.external = member("external", Organization.objects.create(kind="staff", name="Other"))
        cls.admin = member("admin", team, "admin")
        cls.inquiry = {
            "organization": "Test lead",
            "message": "Private project",
            "email": "test@example.invalid",
            "consent": "on",
        }

    def setUp(self):
        cache.delete("inquiries:127.0.0.1")
        self.addCleanup(cache.delete, "inquiries:127.0.0.1")

    def test_assigned_only_transfer_and_close(self):
        self.assertRedirects(
            self.client.post("/fr/partenariats/", self.inquiry), "/fr/partenariats/"
        )
        item = Inquiry.objects.get()
        detail = f"/en/business/{item.pk}/"
        self.assertEqual(item.owner_grant, self.first)
        job = Delivery.objects.get(event="new", channel="app", membership=self.first)
        self.assertTrue(current(job))
        self.assertEqual(self.client.get(detail).status_code, 404)
        for other in [self.external, self.admin, self.second]:
            self.client.force_login(other.user)
            self.assertNotContains(
                self.client.get("/en/business/"),
                "Test lead",
                status_code=404 if other == self.admin else 200,
            )
            self.assertEqual(self.client.get(detail).status_code, 404)
            self.assertEqual(self.client.post(detail, {}).status_code, 404)
        self.client.force_login(self.first.user)
        self.assertContains(self.client.get("/fr/business/?kind=partnerships"), "Test lead")
        self.assertContains(self.client.get(detail), "Private project")
        data = {"version": 0, "status": "opportunity", "owner_grant": self.first.pk}
        self.assertContains(self.client.post(detail, data), "Required for this stage.")
        data.update(
            due_date=(timezone.localdate() - timedelta(days=1)).isoformat(),
            next_action="Check details",
        )
        self.assertRedirects(self.client.post(detail, data), detail)
        self.assertEqual(self.client.post(detail, data).status_code, 409)
        self.assertContains(self.client.get("/en/business/?status=overdue"), "Check details")
        self.assertNotContains(self.client.get("/en/business/?status=closed"), "Check details")
        data["version"] = 1
        for outsider in [self.external, self.admin]:
            data["owner_grant"] = outsider.pk
            self.assertContains(self.client.post(detail, data), "Select a valid choice")
        data["owner_grant"] = self.second.pk
        self.assertRedirects(self.client.post(detail, data), "/en/business/")
        self.assertFalse(current(job))
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.client.force_login(self.second.user)
        data.update(version=2, status="closed")
        self.assertContains(self.client.post(detail, data), "Required for this stage.")
        data["outcome"] = "Issue resolved"
        self.assertRedirects(self.client.post(detail, data), detail)
        self.assertContains(self.client.get(detail), "Issue resolved")
        self.assertEqual(self.client.post(detail, data).status_code, 404)
        item.refresh_from_db()
        self.assertEqual(len(item.history), 3)
        self.assertEqual(item.owner_grant, self.second)
        self.assertIsNone(item.due_date)
        self.assertEqual(AuditEvent.objects.filter(action="inquiry_updated").count(), 3)

    def test_claim_unassigned_and_suspended_intakes(self):
        Membership.objects.filter(role="business").update(active=False)
        self.assertRedirects(self.client.post("/en/contact/", self.inquiry), "/en/contact/")
        self.assertIsNone(Inquiry.objects.get().owner_id)
        Membership.objects.filter(role="business").update(active=True)
        self.client.force_login(self.first.user)
        queue = self.client.get("/en/business/")
        self.assertNotContains(queue, "Test lead")
        self.assertContains(queue, "Claim next inquiry")
        self.assertEqual(self.client.get("/en/business/claim/").status_code, 405)
        self.client.post("/en/business/claim/")
        self.assertEqual(Inquiry.objects.get().owner_id, self.first.user_id)
        Membership.objects.filter(pk=self.first.pk).update(active=False)
        self.client.force_login(self.external.user)
        self.client.post("/en/business/claim/")
        self.assertEqual(Inquiry.objects.get().owner_id, self.first.user_id)
        self.client.force_login(self.second.user)
        self.client.post("/en/business/claim/")
        self.assertEqual(Inquiry.objects.get().owner_id, self.second.user_id)

    def test_permission_required_for_lead_and_client_source(self):
        client = member(
            "client", Organization.objects.create(name="Client", kind="client"), "client"
        )
        self.client.force_login(client.user)
        self.assertEqual(self.client.post("/en/business/new/", self.inquiry).status_code, 404)
        self.client.post("/en/contact/", self.inquiry)
        self.assertTrue(Inquiry.objects.filter(kind="client", owner_grant=self.first).exists())
        self.client.force_login(self.second.user)
        self.assertContains(
            self.client.get("/fr/business/new/"), "Nouvelle opportunité commerciale"
        )
        self.client.post("/fr/business/new/", dict(self.inquiry, consent=""))
        self.assertFalse(Inquiry.objects.filter(kind="commercial").exists())
        self.assertEqual(self.client.post("/fr/business/new/", self.inquiry).status_code, 302)
        self.assertTrue(
            Inquiry.objects.filter(kind="commercial", owner_grant=self.second, lang="fr").exists()
        )

    def test_queue_filter_pagination_and_language(self):
        Inquiry.objects.bulk_create(
            [
                Inquiry(
                    kind="contact",
                    lang="en",
                    organization=f"Lead {i}",
                    owner_grant=self.first,
                    owner=self.first.user,
                )
                for i in range(21)
            ]
        )
        self.client.force_login(self.first.user)
        first = self.client.get("/fr/business/?kind=contact&status=new")
        self.assertContains(first, "Suivant")
        self.assertContains(first, "kind=contact&amp;status=new&amp;page=2")
        self.assertEqual(len(first.context["pages"]), 20)
        second = self.client.get("/en/business/?kind=contact&status=new&page=2")
        self.assertEqual(len(second.context["pages"]), 1)
        self.assertContains(second, "Previous")
