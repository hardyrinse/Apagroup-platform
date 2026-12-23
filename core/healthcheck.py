"""Probe the app over loopback with the configured virtual host, without redirects."""

import json
import os
from http.client import HTTPConnection
from urllib.parse import urlsplit


def check():
    host = urlsplit(os.environ["SITE_URL"]).netloc
    connection = HTTPConnection("127.0.0.1", 8000, timeout=4)
    try:
        connection.request("GET", "/healthz/", headers={"Host": host, "X-Forwarded-Proto": "https"})
        response = connection.getresponse()
        if response.status != 200 or json.loads(response.read()) != {"status": "ok"}:
            raise SystemExit("Health probe failed")
    finally:
        connection.close()


if __name__ == "__main__":
    check()
