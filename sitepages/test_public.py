"""T01 – crawl the real site and exercise the public submission boundaries."""

from datetime import timedelta
from html.parser import HTMLParser
from secrets import token_urlsafe
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree import ElementTree

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from accounts.models import Membership, Organization
from sourcing.models import Invitation

from .models import Country, Inquiry, Interest, Page, Place, Taxon
from .paths import path_for


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.destinations = set()
        self.alternates = {}
        self.lang = self.canonical = self.description = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "html":
            self.lang = values["lang"]
        if tag == "a" and values.get("href") != "#main":
            self.destinations.add(values["href"])
        if tag == "link":
            if values["rel"] == "canonical":
                self.canonical = values["href"]
            if values["rel"] == "alternate":
                self.alternates[values["hreflang"]] = values["href"]
        if tag == "meta" and values.get("name") == "description":
            self.description = values["content"]


class DirectoryTests(TestCase):
    def test_africa_and_location_hierarchy(self):
        countries = Country.objects.filter(is_african=True)
        self.assertSetEqual(
            set(countries.values_list("code", flat=True)),
            set(
                "DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS "
                "LR LY MG MW ML MR MU MA MZ NA NE NG RW ST SN SC SL SO ZA SS SD TZ TG TN UG ZM ZW".split()
            ),
        )
        self.assertFalse(countries.filter(name_fr="").exists())
        self.assertTrue(Country.objects.filter(is_african=False).exists())
        city = Place.objects.create(
            country_id="KE", kind="city", name_en="Nairobi", name_fr="Nairobi"
        )
        site = Place(country_id="GH", kind="site", parent=city, name_en="Site", name_fr="Site")
        with self.assertRaises(ValidationError):
            site.full_clean()
        site.country_id = "KE"
        site.full_clean()
        site.save()
        city.parent = site
        with self.assertRaises(ValidationError):
            city.full_clean()

    def test_crawl_both_sitemaps_and_navigation(self):
        pages = [*Page.objects.filter(kind="section").exclude(pk="request"), *Taxon.objects.all()]
        self.assertEqual(len(pages), 153)
        self.assertEqual(Taxon.objects.filter(kind="division").count(), 12)
        self.assertEqual(Taxon.objects.filter(kind="category").count(), 121)
        robots = self.client.get("/robots.txt")
        anchors = set()
        visited = set()
        for lang in ("en", "fr"):
            index = f"/sitemap-{lang}.xml"
            self.assertContains(robots, settings.SITE_URL + index)
            sitemap = self.client.get(index)
            self.assertEqual(sitemap.status_code, 200)
            xml = ElementTree.fromstring(sitemap.content)
            destinations = {
                item[0].text: {link.attrib["hreflang"]: link.attrib["href"] for link in item[1:]}
                for item in xml
            }
            self.assertEqual(len(destinations), len(pages))
            for page in pages:
                with self.subTest(lang=lang, code=page.pk):
                    url = page.url(lang)
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    links = Links()
                    links.feed(response.content.decode())
                    self.assertEqual(links.lang, lang)
                    self.assertEqual(links.canonical, settings.SITE_URL + url)
                    self.assertTrue(links.description)
                    self.assertEqual(
                        links.alternates,
                        {loc: settings.SITE_URL + page.url(loc) for loc in ("en", "fr")},
                    )
                    self.assertEqual(links.alternates, destinations[links.canonical])
                    visited.add(url)
                    for href in links.destinations:
                        self.assertTrue(href and href != "#")
                        anchors.add(urljoin(url, href))
        # Include all distinct preselected request actions, the footer and sign-in routes.
        for url in sorted(anchors - visited):
            if url.startswith("/"):
                with self.subTest(url=url):
                    linked = self.client.get(url, follow=True)
                    self.assertEqual(linked.status_code, 200)

    def test_search_and_persistence_through_login(self):
        topic = Taxon.objects.get(pk="F04")
        password = token_urlsafe()
        email = "portal@example.invalid"
        user = User.objects.create_user(username=email, email=email, password=password)
        Membership.objects.create(
            user=user,
            organization=Organization.objects.create(name="User", kind="client"),
            role="client",
        )
        for lang in ("en", "fr"):
            listing = self.client.get(path_for("services", lang), {"q": topic.label(lang)})
            self.assertContains(listing, topic.url(lang))
            request = path_for("request", lang)
            detail = self.client.get(topic.url(lang))
            self.assertContains(detail, request + "?category=F04")
            resp = self.client.get(request, {"category": "F04"})
            target = parse_qs(urlsplit(resp.url).query)["next"][0]
            self.assertEqual(target, f"/{lang}/cases/new/?category=F04")
            self.assertEqual(self.client.get(request, {"category": "missing"}).status_code, 404)
            draft = self.client.post(resp.url, {"email": email, "password": password}, follow=True)
            self.assertRedirects(draft, target)
            self.assertEqual(draft.context["draft"]["category"].value(), "F04")
            self.client.logout()


class PublicActionTests(TestCase):
    def setUp(self):
        cache.delete("inquiries:127.0.0.1")
        self.addCleanup(cache.delete, "inquiries:127.0.0.1")

    def test_public_forms_consent_and_rate_limit(self):
        browser = Client(enforce_csrf_checks=True)
        values = {"email": "test@example.invalid", "message": "Planning", "organization": "Fixture"}
        self.assertEqual(browser.post("/en/contact/", values).status_code, 403)
        for lang in ("fr", "en"):
            for key in ("contact", "partnerships"):
                url = path_for(key, lang)
                browser.get(url)
                values["csrfmiddlewaretoken"] = browser.cookies["csrftoken"].value
                self.assertContains(browser.post(url, values), 'role="alert"')
                self.assertContains(
                    browser.post(url, dict(values, email="bad", consent="on")), 'role="alert"'
                )
                self.assertFalse(Inquiry.objects.filter(lang=lang, kind=key).exists())
                self.assertRedirects(browser.post(url, dict(values, consent="on")), url)
                self.assertTrue(Inquiry.objects.filter(lang=lang, kind=key, owner=None).exists())
        self.assertEqual(browser.post(url, dict(values, consent="on")).status_code, 302)
        self.assertContains(browser.post(url, dict(values, consent="on")), 'role="alert"')
        self.assertEqual(Inquiry.objects.count(), 5)

    def test_opportunity_scope_and_deadline(self):
        page = Page.objects.create(
            code="sample",
            kind="opportunities",
            active=True,
            slug_en="school",
            slug_fr="ecole",
            name_en="School",
            name_fr="École",
            date=timezone.localdate(),
            deadline=timezone.now() + timedelta(days=3),
        )
        for lang in ("fr", "en"):
            self.assertContains(self.client.get(path_for("opportunities", lang)), page.url(lang))
            self.assertEqual(self.client.post(page.url(lang)).status_code, 404)
        for role in ["business", "client", "supplier"]:
            user = User.objects.create_user(username=role)
            team = Organization.objects.create(
                name=role, kind="staff" if role == "business" else role
            )
            Membership.objects.create(user=user, role=role, organization=team)
            self.client.force_login(user)
            if role != "supplier":
                self.assertEqual(self.client.post(page.url("en")).status_code, 404)
        self.assertContains(self.client.get(page.url("fr")), "Manifester mon intérêt")
        for lang in ("fr", "en"):
            self.assertRedirects(self.client.post(page.url(lang)), page.url(lang))
        interest = Interest.objects.get()
        self.assertEqual(interest.organization, team)
        item = Inquiry.objects.get(interest=interest)
        self.assertEqual(item.message, "École")
        self.assertEqual(item.owner.username, "business")
        self.assertFalse(Invitation.objects.exists())
        page.deadline = timezone.now()
        page.save()
        self.assertEqual(self.client.post(page.url("en")).status_code, 404)
        page.active = False
        page.save()
        self.assertEqual(self.client.get(page.url("en")).status_code, 404)
