"""Rehearse authenticated STARTTLS enrollment using only synthetic data on loopback."""

import os
import secrets
import socket
import ssl
import subprocess
from email import message_from_bytes
from email.policy import default
from pathlib import Path
from tempfile import TemporaryDirectory

import django
from aiosmtpd.controller import Controller


class Sink:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, server, session, envelope):
        if not session.ssl or not session.authenticated:
            return "530 Require authenticated TLS"
        self.messages.append(message_from_bytes(envelope.content, policy=default))
        return "250 Accepted"


def exercise(folder):
    from django.core.management import call_command
    from django.test import Client, override_settings

    call_command("migrate", verbosity=0)
    cert, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    os.environ["SSL_CERT_FILE"] = str(cert)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    sink = Sink()
    password = secrets.token_urlsafe(32)
    host = "127.0.0.1"
    with socket.socket() as sock:
        sock.bind((host, 0))
        port = sock.getsockname()[1]
    server = Controller(
        sink,
        hostname=host,
        port=port,
        tls_context=context,
        require_starttls=True,
        auth_required=True,
        auth_callback=lambda mechanism, user, secret: user == b"qa" and secret == password.encode(),
    )
    server.start()
    try:
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
            EMAIL_HOST=host,
            EMAIL_PORT=port,
            EMAIL_USE_TLS=True,
            EMAIL_HOST_USER="qa",
            EMAIL_HOST_PASSWORD=password,
        ):
            for lang, title in (("en", "Verify your email"), ("fr", "Vérifiez votre adresse")):
                email = f"{lang}@example.invalid"
                response = Client().post(
                    f"/{lang}/accounts/register/",
                    {
                        "email": email,
                        "role": "client",
                        "organization": "QA",
                        "notice": "on",
                    },
                )
                assert response.status_code == 200 and len(sink.messages) == 1
                message = sink.messages.pop()
                assert message["To"] == email and title in message["Subject"]
                assert (
                    f"https://qa.example.invalid/{lang}/accounts/confirm/" in message.get_content()
                )
    finally:
        server.stop()
    print("EN and FR registration messages received over authenticated STARTTLS on loopback")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        os.environ.pop("PGDATABASE", None)
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings",
            APA_ENV="local",
            APA_DATA=directory,
            SITE_URL="https://qa.example.invalid",
        )
        django.setup()
        exercise(Path(directory))
