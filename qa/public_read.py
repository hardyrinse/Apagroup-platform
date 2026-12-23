"""Bounded public route rehearsal against a disposable local Compose release only."""

import argparse
import statistics
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from time import perf_counter
from urllib.parse import urlsplit
from xml.etree import ElementTree


def read(port, path):
    start = perf_counter()
    connection = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(
            "GET", path, headers={"Host": "release.example.invalid", "X-Forwarded-Proto": "https"}
        )
        response = connection.getresponse()
        assert response.status == 200, (path, response.status)
        data = response.read()
        return data, (perf_counter() - start) * 1000
    finally:
        connection.close()


def check(port):
    paths = []
    for lang in ("en", "fr"):
        xml, _ = read(port, f"/sitemap-{lang}.xml")
        links = ElementTree.fromstring(xml).findall(".//{*}loc")
        assert 10 <= len(links) <= 500
        for link in links:
            parsed = urlsplit(link.text or "")
            assert parsed.netloc == "release.example.invalid" and parsed.path.startswith(
                f"/{lang}/"
            )
            paths.append(parsed.path)
    assert len(set(paths)) == len(paths)

    def page(path):
        body, elapsed = read(port, path)
        assert f'lang="{path[1:3]}"'.encode() in body, path
        return elapsed

    start = perf_counter()
    with ThreadPoolExecutor(8) as pool:
        timings = list(pool.map(page, paths))
    elapsed = perf_counter() - start
    print(
        f"{len(paths)} pages in {elapsed:.2f}s, {len(paths) / elapsed:.1f} requests/s,"
        f" median {statistics.median(timings):.0f}ms,"
        f" p95 {statistics.quantiles(timings, n=20)[-1]:.0f}ms, max {max(timings):.0f}ms"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    check(parser.parse_args().port)
