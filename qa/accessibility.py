"""Automated WCAG rules on isolated browser fixtures. Do not print form data."""

from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]

AXE = ROOT / "qa/a11y/node_modules/axe-core/axe.min.js"


def check_page(page, label):
    failures = page.evaluate("""async () => {
        const result = await axe.run({runOnly: {type:'tag', values:[
            'wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa'
        ]}});
        return result.violations.map(rule => ({
            rule:rule.id, selectors:rule.nodes.map(node => node.target)
        }));
    }""")
    assert not failures, (label, failures)


def public_samples(page, base):
    page.add_init_script(path=AXE)
    for lang, width in (("fr", 320), ("en", 1440)):
        page.set_viewport_size({"width": width, "height": 900})
        with urlopen(base + f"/sitemap-{lang}.xml", timeout=5) as response:
            root = ElementTree.parse(response)
        paths = [urlsplit(el.text or "").path for el in root.iterfind(".//{*}loc")]
        sections = [p for p in paths if p.count("/") <= 3]
        assert len(sections) >= 13
        samples = sections + [p for p in paths if p.count("/") > 3][:2]
        samples.extend(f"/{lang}/accounts/{s}/" for s in ("register", "login", "reset"))
        for path in samples:
            assert path.startswith(f"/{lang}/")
            assert page.goto(base + path).ok
            check_page(page, path)
        print(lang, len(samples), "automated accessibility samples passed")
