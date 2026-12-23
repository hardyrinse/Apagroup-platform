"""Run against a disposable database with real browser requests and a local mail sink."""

import email
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import date, timedelta
from email.policy import default
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def local_server(data):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = "127.0.0.1:%d" % sock.getsockname()[1]
    base = "http://" + address
    environment = dict(os.environ, APA_DATA=str(data), APA_ENV="local", SITE_URL=base)
    for name in ["PGDATABASE", "APA_CLAMDSCAN", "APA_CLAMD_SOCKET"]:
        environment.pop(name, None)

    def manage(*command):
        subprocess.run(
            [sys.executable, "manage.py", *command], cwd=ROOT, env=environment, check=True
        )

    manage("migrate", "--noinput", "--verbosity", "0")
    manage("seed_public")
    process = subprocess.Popen(
        [sys.executable, "-m", "gunicorn", "config.wsgi", "--no-control-socket", "--bind", address],
        cwd=ROOT,
        env=environment,
    )
    try:
        for _ in range(80):
            if process.poll() is not None:
                raise RuntimeError("Gunicorn stopped")
            try:
                with urlopen(base + "/healthz/", timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Readiness timed out")
        yield base, manage
    finally:
        process.terminate()
        process.wait(timeout=15)


def layouts(page, base):
    page.add_init_script("""window.cls=0;
    new PerformanceObserver(list=>list.getEntries().forEach(e=>{
      if (!e.hadRecentInput) window.cls+=e.value
    })).observe({type:"layout-shift", buffered:true})""")
    for lang in ("en", "fr"):
        for width in (320, 390, 768, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.goto(base + f"/{lang}/").ok
            expect(page.locator("html")).to_have_attribute("lang", lang)
            expect(page.locator("h1")).to_be_visible()
            expect(page.locator(".directory .offer")).to_have_count(12)
            page.keyboard.press("Tab")
            expect(page.locator(".skip")).to_be_focused()
            if page.locator(".menu").is_visible():
                page.locator(".menu").focus()
                page.keyboard.press("Enter")
                expect(page.locator("#primary")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.locator(".menu")).to_be_focused()
            else:
                page.locator(".drop summary").first.focus()
                page.keyboard.press("Enter")
                page.keyboard.press("Escape")
                expect(page.locator(".drop summary").first).to_be_focused()
            page.evaluate("document.activeElement.blur()")
            page.screenshot(path=f"test-results/{lang}-{width}.png")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (lang, width)
            print(
                lang,
                width,
                page.evaluate(
                    """({loadMs:Math.round(performance.getEntriesByType('navigation')[0].loadEventEnd),cls})"""
                ),
            )
    page.evaluate("document.body.style.zoom='200%'")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.set_viewport_size({"width": 390, "height": 850})


def mobile_connection(page, base):
    protocol = page.context.new_cdp_session(page)
    protocol.send("Network.enable")
    protocol.send("Network.setCacheDisabled", {"cacheDisabled": True})
    protocol.send(
        "Network.emulateNetworkConditions",
        {"offline": False, "latency": 120, "downloadThroughput": 200000, "uploadThroughput": 80000},
    )
    try:
        assert page.goto(base + "/fr/contact/").ok
        page.fill("[name=organization]", "Coopérative")
        page.fill("[name=message]", "Transport")
        page.route("**/en/contact/", lambda route: route.abort("internetdisconnected"), times=1)
        page.locator(".switch a").click()
        expect(page.locator("main [role=alert]")).to_be_visible()
        expect(page.locator("[name=message]")).to_have_value("Transport")
        start = time.monotonic()
        page.locator(".switch a").click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        switch_ms = round(1000 * (time.monotonic() - start))
        expect(page.locator("[name=organization]")).to_have_value("Coopérative")
        expect(page.locator("[name=message]")).to_have_value("Transport")
        print(
            "Cold contact page, 120 ms latency, 1.6 Mbit/s",
            page.evaluate(
                "({loadMs:Math.round(performance.getEntriesByType('navigation')[0].loadEventEnd),cls})"
            ),
            "language switch ms",
            switch_ms,
        )
    finally:
        protocol.detach()


def journey(page, base, data, lang, check=lambda page, name: None):
    start = "/fr/demande/" if lang == "fr" else "/en/request/"
    page.goto(base + start + "?category=F04")
    page.locator("main a[href*='/accounts/register/']").click()
    email_address = lang + "-intake@example.invalid"
    password = secrets.token_urlsafe(32)
    page.fill('[name="email"]', email_address)
    page.fill('[name="organization"]', "Testing Cooperative")
    page.check('[name="notice"]')
    sent = set((data / "mail").glob("*"))
    page.locator("main button[type=submit]").click()
    (message_file,) = set((data / "mail").glob("*")) - sent
    body = (
        email.message_from_bytes(message_file.read_bytes(), policy=default)
        .get_payload(decode=True)
        .decode()
    )
    link = next(line for line in body.splitlines() if line.startswith(base + "/"))
    assert link.startswith(base + "/")
    page.goto(link)
    check(page, lang + " verification")
    page.fill('[name="code"]', re.search(r"\b[0-9]{6}\b", body)[0])
    for name in ("new_password1", "new_password2"):
        page.fill(f'[name="{name}"]', password)
    page.locator("main button[type=submit]").click()
    page.fill('[name="email"]', email_address)
    page.fill('[name="password"]', password)
    page.locator("main button[type=submit]").click()
    check(page, lang + " request")
    expect(page.locator("[name=category]")).to_have_value("F04")
    for name, value in {
        "description": "24 ports, installation comprise",
        "quantity": "4",
        "unit": "pcs",
        "destination": "Nairobi",
        "due_date": str(date.today() + timedelta(days=90)),
    }.items():
        page.fill(f'[name="{name}"]', value)
    page.select_option("[name=country]", "KE")
    page.set_input_files(
        "[name=upload]", {"name": "spec.txt", "mimeType": "text/plain", "buffer": b"24 ports"}
    )
    other = "en" if lang == "fr" else "fr"
    page.locator(".switch a").click()
    expect(page.locator("html")).to_have_attribute("lang", other)
    expect(page.locator("[name=country]")).to_have_value("KE")
    expect(page.locator("[name=quantity]")).to_have_value("4")
    expect(page.locator("[name=category]")).to_have_value("F04")
    assert page.locator("[name=upload]").evaluate("e=>e.files[0].name") == "spec.txt"
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.locator("button[value=save]").click()
    expect(page.locator("main")).to_contain_text("24 ports, installation comprise")
    check(page, lang + " draft")
    expect(page.locator("main")).to_contain_text("spec.txt")
    page.locator(".switch a").click()
    expect(page.locator("html")).to_have_attribute("lang", lang)
    page.check("[name=confirm]")
    page.locator("button[value=submit]").click()
    expect(page.locator("main")).to_contain_text(re.compile("APA-[A-F0-9]{16}"))
    check(page, lang + " submission")
    page.goto(base + "/" + lang + "/portal/")
    check(page, lang + " portal")
    page.locator('form[action$="/logout/"] button').click()
    assert page.url == base + "/" + lang + "/"
    print(
        lang,
        "registration → email confirmation → draft → switch language → submit → sign out passed",
    )


if __name__ == "__main__":
    with (
        TemporaryDirectory() as directory,
        local_server(Path(directory)) as (base, manage),
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch(
            executable_path=os.getenv("CHROMIUM") or shutil.which("chromium")
        )
        page = browser.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "response",
            lambda response: (
                errors.append(str(response.status)) if response.status >= 400 else None
            ),
        )
        layouts(page, base)
        mobile_connection(page, base)
        if "--a11y" in sys.argv:
            from qa.accessibility import check_page, public_samples

            public_samples(page, base)
            for locale, width in (("fr", 390), ("en", 1440)):
                page.set_viewport_size({"width": width, "height": 900})
                journey(page, base, Path(directory), locale, check_page)
        else:
            for locale in ("fr", "en"):
                journey(page, base, Path(directory), locale)
        assert not errors, errors
        browser.close()
        manage("process_jobs")
