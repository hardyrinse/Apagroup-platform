"""Check production settings and build assets using synthetic, process-only inputs."""

import os
import secrets
import subprocess
import sys

if __name__ == "__main__":
    environment = dict(
        os.environ,
        APA_ENV="production",
        APA_HTTPS_SUBDOMAINS="1",
        APA_HSTS_PRELOAD="1",
        SECRET_KEY=secrets.token_urlsafe(64),
        SITE_URL="https://release.example.invalid",
        EMAIL_HOST="smtp.example.invalid",
        EMAIL_HOST_USER="test",
        EMAIL_HOST_PASSWORD=secrets.token_hex(24),
        DEFAULT_FROM_EMAIL="test@example.invalid",
        PGDATABASE="config_check",
    )
    for command in (
        ["check", "--deploy", "--fail-level", "WARNING"],
        ["collectstatic", "--noinput"],
    ):
        subprocess.run([sys.executable, "manage.py", *command], check=True, env=environment)
