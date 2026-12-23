"""Bilingual publication workflow and archival checks T10."""

from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone
from PIL import Image as Raster

from accounts.models import Membership, Organization
from cases.models import Case
from operations.models import AuditEvent

from .models import Image, Page, Revision, Taxon

BASE = "/fr/site-editor/"
APPROVE = {"action": "release", "reviewed_en": "on", "reviewed_fr": "on"}


def session(role, org, username):
    user = User.objects.create_user(username)
    Membership.objects.create(user=user, role=role, organization=org)
    client = Client()
    client.force_login(user)
    return client


def png():
    stream = BytesIO()
    Raster.new("RGB", (24, 24)).save(stream, format="PNG")
    return SimpleUploadedFile("test.png", stream.getvalue(), content_type="image/png")


class PublishingTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="Editorial", kind="staff")
        self.author = session("editor", org, "writer")
        self.reviewer = session("editor", org, "reviewer")
        self.admin = session("admin", org, "operator")
        self.category = {
            "name_en": "New networks",
            "name_fr": "Nouveaux réseaux",
            "version": 1,
            "active": "on",
            "parent": "D",
        }
        self.path = "edit/taxon/F04/"

    def submit(self, path, data):
        draft = self.author.post(BASE + path, data)
        self.assertEqual(draft.status_code, 302)
        self.assertContains(self.author.get(draft.url), data["name_fr"])
        self.assertEqual(self.author.post(draft.url, {"action": "submit"}).status_code, 302)
        return draft.url

    def publish(self, path, data):
        url = self.submit(path, data)
        response = self.reviewer.post(url, APPROVE, follow=True)
        self.assertEqual(response.status_code, 200)
        return response.context["rev"]

    def test_separation_of_duties_redirect_archive_reseed(self):
        self.assertContains(self.author.get(BASE + "?section=taxon&q=F04"), "F04")
        self.assertContains(self.author.get(BASE + self.path), "Équipements réseau")
        obj = Taxon.objects.get(pk="F04")
        case = Case.objects.create(
            organization=Organization.objects.create(kind="client", name="Client"), category=obj
        )
        old = obj.url("fr")
        url = self.submit(self.path, self.category)
        self.assertContains(self.author.get(BASE + "?section=revisions"), "Nouveaux réseaux")
        for actor in (self.admin, self.client, self.author):
            self.assertEqual(actor.post(url, APPROVE).status_code, 404)
        self.reviewer.post(url, {"action": "release", "reviewed_fr": "on"})
        self.assertContains(self.client.get(old), "Équipements réseau")
        self.reviewer.post(url, APPROVE)
        obj.refresh_from_db()
        self.assertEqual(obj.parent_id, "D")
        self.assertRedirects(self.client.get(old), obj.url("fr"), status_code=301)
        self.assertContains(self.client.get(obj.url("en")), "New networks")
        self.assertEqual(self.reviewer.post(url, APPROVE).status_code, 404)
        data = dict(self.category, version=2)
        data.pop("active")
        self.assertEqual(self.publish(self.path, data).status, "withdrawn")
        self.assertEqual(self.client.get(old).status_code, 404)
        self.assertEqual(self.client.get(obj.url("en")).status_code, 404)
        call_command("seed_public")
        call_command("seed_public")
        obj.refresh_from_db()
        self.assertFalse(obj.active)
        self.assertEqual(Case.objects.get(pk=case.pk).category.name_en, "New networks")
        self.assertEqual(Revision.objects.filter(code=obj.pk).count(), 2)
        self.assertTrue(AuditEvent.objects.filter(action="content_withdrawn").exists())

    def test_new_nested_taxon_cycle_stale_and_slug_conflicts(self):
        rev = self.publish(
            "new/product/", dict(self.category, version=0, parent="F04", industries=["digital"])
        )
        self.assertEqual(rev.status, "published")
        item = Taxon.objects.get(pk=rev.code)
        self.assertTrue(item.industries.filter(pk="digital").exists())
        self.assertEqual(
            self.publish(
                self.path, dict(self.category, parent=item.pk, name_en="Nested", name_fr="Imbriqué")
            ).status,
            "submitted",
        )
        item.refresh_from_db()
        self.assertEqual(item.parent_id, "F04")
        self.assertEqual(self.publish(self.path, self.category).status, "submitted")
        data = dict(self.category, name_en="Routers", name_fr="Routeurs")
        stale = self.submit(self.path, data)
        self.assertEqual(self.publish(self.path, dict(data, name_en="Other")).status, "published")
        response = self.reviewer.post(stale, APPROVE, follow=True)
        self.assertContains(response, "nouvelle version")
        self.assertEqual(Taxon.objects.get(pk="F04").name_en, "Other")

    def test_revise_legal_page_and_restore_draft(self):
        data = dict(
            name_en="Terms", name_fr="Conditions", body_en="Review", body_fr="Révision", version=1
        )
        url = self.submit("edit/page/terms/", data)
        self.reviewer.post(url, {"action": "return"})
        pk = Revision.objects.get().pk
        path = f"revise/{pk}/"
        self.assertEqual(self.reviewer.get(BASE + path).status_code, 404)
        rev = self.publish(path, dict(data, body_en="Updated"))
        self.assertEqual(rev.status, "published")
        self.assertContains(self.client.get("/en/terms/"), "Updated")
        self.assertTrue(Revision.objects.filter(status="superseded").exists())

    def test_image_visibility_review_and_seo(self):
        data = dict(
            name_en="Update",
            name_fr="Bilan",
            version=0,
            body_en="Market",
            body_fr="Marché",
            date=timezone.localdate(),
            seo_fr="Aperçu récent",
            source="https://example.org/data",
            attribution="Test",
            active="on",
            footer="on",
            menu="on",
            alt_fr="Test FR",
            alt_en="Test EN",
        )
        new = "new/insights/"
        invalid = self.author.post(
            BASE + new,
            dict(data, picture=SimpleUploadedFile("bad.png", b"invalid", content_type="image/png")),
        )
        self.assertContains(invalid, "JPEG")
        self.assertEqual(Image.objects.count(), 0)
        self.assertEqual(
            self.author.post(BASE + new, dict(data, picture=png(), alt_en="")).status_code, 200
        )
        url = self.submit(new, dict(data, picture=png()))
        image = Image.objects.get()
        public = f"/en/illustrations/{image.key}/"
        private = BASE + f"preview/{image.key}/"
        self.assertEqual(self.client.get(public).status_code, 404)
        self.assertEqual(self.admin.get(private).status_code, 404)
        self.assertEqual(self.reviewer.get(private)["Content-Type"], "image/webp")
        self.reviewer.post(url, APPROVE)
        self.assertEqual(self.client.get(public).status_code, 200)
        self.assertContains(self.client.get("/fr/analyses/bilan/"), 'alt="Test FR"')
        self.assertContains(self.client.get("/fr/analyses/bilan/"), 'content="Aperçu récent"')
        self.assertContains(self.client.get("/fr/contact/"), 'href="/fr/analyses/bilan/"', count=2)
        post = Page.objects.get(kind="insights")
        data.pop("active")
        self.assertEqual(
            self.publish(f"edit/page/{post.pk}/", dict(data, version=1)).status, "withdrawn"
        )
        self.assertEqual(self.client.get(public).status_code, 404)

    def test_scheduled_opportunity_and_future_sitemap(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        data = dict(
            name_en="Site works",
            name_fr="Travaux",
            version=0,
            body_en="Support",
            body_fr="Appui",
            attribution="Test",
            date=tomorrow,
            deadline=tomorrow.isoformat() + "T12:00",
            active="on",
        )
        invalid = self.author.post(
            BASE + "new/opportunities/",
            dict(data, deadline=timezone.localdate().isoformat() + "T12:00"),
        )
        self.assertContains(invalid, "Échéance antérieure")
        revision = self.publish("new/opportunities/", data)
        self.assertEqual(revision.status, "published")
        obj = Page.objects.get(pk=revision.code)
        self.assertNotContains(self.client.get("/sitemap-en.xml"), obj.url("en"))
        self.assertEqual(self.client.get(obj.url("fr")).status_code, 404)
        self.publish(f"edit/page/{obj.pk}/", dict(data, version=1, date=timezone.localdate()))
        self.assertContains(self.client.get("/sitemap-en.xml"), obj.url("en"))
        self.assertContains(self.client.get(obj.url("fr")), "Travaux")

    def test_complete_taxonomy_and_sorting(self):
        for i, kind in enumerate(
            (
                "division",
                "industry",
                "category",
                "subcategory",
                "product",
                "equipment",
                "professional",
                "classification",
            )
        ):
            data = dict(
                self.category,
                name_en=f"New {kind}",
                name_fr=f"Nouveau {kind}",
                position=-100 + i,
                version=0,
            )
            revision = self.publish(f"new/{kind}/", data)
            self.assertEqual(revision.status, "published")
            obj = Taxon.objects.get(pk=revision.code)
            self.assertEqual(obj.kind, kind)
            self.assertContains(self.client.get(obj.url("fr")), data["name_fr"])
        self.assertEqual(Taxon.objects.first().kind, "division")
        self.assertEqual(Taxon.objects.first().name_en, "New division")
