"""Private version creation. Authorization to edit the parent belongs to each workflow."""

import hashlib
import os
import socket
import struct
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from .i18n import tr
from .models import Document

MAX_FILE = 5 * 1024 * 1024
SIGNATURES = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".txt": ("text/plain", b""),
}


def validate(upload):
    name = upload.name
    ext = Path(name).suffix.lower()
    mime, magic = SIGNATURES.get(ext, (None, None))
    invalid = ValidationError(
        tr(
            "Invalid file. Use TXT, PDF, JPEG or PNG, up to 5 MB.",
            "Fichier incorrect. Utilisez TXT, PDF, JPEG ou PNG, 5 Mo maximum.",
        )
    )
    if (
        not mime
        or not name.isprintable()
        or "/" in name
        or "\\" in name
        or upload.content_type != mime
        or not 0 < upload.size <= MAX_FILE
    ):
        raise invalid
    upload.seek(0)
    data = upload.read(MAX_FILE + 1)
    if len(data) != upload.size or not data.startswith(magic):
        raise invalid
    if ext == ".txt":
        try:
            text = data.decode("utf8")
        except UnicodeDecodeError:
            raise invalid from None
        if (
            not text.strip()
            or any(not c.isprintable() and c not in "\r\n\t" for c in text)
            or data.startswith((b"%PDF-", b"PK\x03\x04", b"X5O!P%@"))
        ):
            raise invalid
    return data, ext


def scanner_configured():
    return bool(os.getenv("APA_CLAMD_SOCKET") or os.getenv("APA_CLAMDSCAN"))


def scan_socket(path, data):
    """Send a bounded INSTREAM request to a local ClamAV daemon, fail closed."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(15)
            client.connect(path)
            client.sendall(b"zINSTREAM\0")
            client.sendall(struct.pack("!I", len(data)) + data + bytes(4))
            reply = bytearray()
            while len(reply) < 256 and not reply.endswith(b"\0"):
                part = client.recv(256 - len(reply))
                if not part:
                    break
                reply.extend(part)
            return "cleared" if reply == b"stream: OK\0" else "quarantined"
    except OSError:
        return "quarantined"


def scan(data, ext):
    if path := os.getenv("APA_CLAMD_SOCKET"):
        return scan_socket(path, data)
    scanner = os.environ.get("APA_CLAMDSCAN")
    if not scanner:
        return "cleared" if ext == ".txt" and not settings.PRODUCTION else "quarantined"
    try:
        result = subprocess.run(
            [scanner, "--no-summary", "-"], input=data, timeout=15, capture_output=True
        )
    except (OSError, subprocess.TimeoutExpired):
        return "quarantined"
    return (
        "cleared"
        if result.returncode == 0 and result.stdout.strip() == b"stream: OK"
        else "quarantined"
    )


@transaction.atomic
def attach(user, parent, upload, classification):
    from operations.services import audit

    data, ext = validate(upload)
    status = scan(data, ext)
    type(parent).objects.select_for_update().get(pk=parent.pk)
    previous = (
        Document.objects.for_object(parent)
        .filter(classification=classification)
        .order_by("-version")
        .first()
    )
    doc = Document.objects.create(
        owner=user,
        parent=parent,
        classification=classification,
        original_name=upload.name,
        data=data,
        digest=hashlib.sha256(data).hexdigest(),
        version=previous.version + 1 if previous else 1,
        status=status,
    )
    audit(user, "file_" + status, doc)
    return doc
