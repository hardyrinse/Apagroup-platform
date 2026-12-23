"""Check the socket adapter with a real, offline clamd and one benign test marker."""

import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import django

IMAGE = "clamav/clamav:stable_base@sha256:ee425afd8686954aa1cb6588d92d38ede7b26323e8a1c16b4a9fa1d05032463a"


def exercise(folder):
    from core.files import MAX_FILE, scan_socket

    marker = b"APA scanner adapter fixture 2026"
    (folder / "test.ndb").write_text(f"APA.Fixture:0:*:{marker.hex()}\n")
    (folder / "clamd.conf").write_text(
        "Foreground yes\nDatabaseDirectory /fixture\nLocalSocket /fixture/clamd.ctl\n"
        "LocalSocketMode 600\nStreamMaxLength 10M\n"
    )
    sock = str(folder / "clamd.ctl")
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--network",
            "none",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{folder}:/fixture",
            "--entrypoint",
            "clamd",
            IMAGE,
            "--config-file=/fixture/clamd.conf",
        ],
        text=True,
    ).strip()
    try:
        for _ in range(100):
            if scan_socket(sock, b"Ordinary attachment") == "cleared":
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Offline clamd did not accept a clean file")
        assert scan_socket(sock, marker) == "quarantined"
        assert scan_socket(sock, b"x" * MAX_FILE) == "cleared"
    finally:
        subprocess.run(["docker", "stop", "-t", "3", container], check=False)
    assert scan_socket(sock, b"Ordinary attachment") == "quarantined"
    print("ClamAV socket passed clean, marker, maximum size and offline checks")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings", APA_ENV="local", APA_DATA=directory
        )
        django.setup()
        exercise(Path(directory))
