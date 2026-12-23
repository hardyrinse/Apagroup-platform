"""Create a new, owner-only database snapshot without replacing prior backups."""

import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone


class Command(BaseCommand):
    help = "Capture the database, including all document versions and the delivery ledger."

    def add_arguments(self, parser):
        parser.add_argument("output", type=Path)

    def handle(self, *args, **options):
        output = options["output"].resolve()
        if output.is_relative_to(settings.STATIC_ROOT) or any(
            output.is_relative_to(folder) for folder in settings.STATICFILES_DIRS
        ):
            raise CommandError("Refusing a public backup location")
        temporary = output.with_name(output.name + ".partial")
        connection.ensure_connection()
        if output.exists() or temporary.exists():
            raise CommandError("Choose a new backup path")
        with os.fdopen(
            os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
        ) as destination:
            if connection.vendor == "sqlite":
                with closing(sqlite3.connect(temporary)) as db:
                    connection.connection.backup(db)
                    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                        raise CommandError("Database integrity check failed")
            elif connection.vendor == "postgresql":
                # Use the same libpq environment as Django. Never pass credentials as arguments.
                subprocess.run(
                    ["pg_dump", "--format=custom", "--no-password", "--no-owner"],
                    stdout=destination,
                    check=True,
                )
                destination.flush()
                subprocess.run(
                    ["pg_restore", "--list", str(temporary)], stdout=subprocess.DEVNULL, check=True
                )
            else:
                raise CommandError("Unsupported database")
            os.fsync(destination.fileno())
        os.link(temporary, output)
        temporary.unlink()
        (settings.LOCAL_DIR / "last-backup.txt").write_text(timezone.now().isoformat())
        self.stdout.write("Snapshot created")
