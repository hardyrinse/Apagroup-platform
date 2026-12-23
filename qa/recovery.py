"""Synthetic data only. Execute both full journeys on either side of a SQLite restore."""

import os
import shutil
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import django


def exercise(restore, folder):
    from django.conf import settings
    from django.core import mail
    from django.core.management import call_command
    from django.db import connection
    from django.test import Client
    from django.test.utils import setup_test_environment

    from cases.models import Case
    from core.models import Document
    from core.test_journey import ProcurementJourney
    from operations.models import Delivery

    setup_test_environment()
    call_command("migrate", verbosity=0)
    call_command("seed_public")
    if restore:
        assert Case.objects.filter(status="closed").count() == 1
        docs = Document.objects.all()
        assert docs.count() > 1
        for doc in docs:
            assert sha256(bytes(doc.data)).hexdigest() == doc.digest
            assert Client().get(doc.download_url("fr")).status_code == 404
        spec = Document.objects.for_object(Case.objects.get()).first()
        authorized, unauthorized = Client(), Client()
        authorized.force_login(spec.owner)
        unauthorized.force_login(Case.objects.get().evaluator)
        assert authorized.get(spec.download_url("en")).content == bytes(spec.data)
        assert unauthorized.get(spec.download_url("en")).status_code == 404
        assert Delivery.objects.filter(state="sent").exists()
        call_command("process_jobs")
        assert len(mail.outbox) == 0
        # Use separate synthetic identities for the second procurement run.
        from django.contrib.auth.models import User

        from accounts.models import Membership

        # Only the nine known synthetic accounts may ever be changed here.
        names = {
            "officer",
            "evaluator",
            "approver",
            "verifier",
            "client",
            "unrelated",
            "supplier",
            "alternate",
            "uninvited",
        }
        if (
            set(User.objects.values_list("username", flat=True)) != names
            or User.objects.exclude(email__endswith="@example.invalid").exists()
        ):
            raise RuntimeError("Unexpected restore fixture")
        Membership.objects.filter(user__username__in=names).update(active=False)
        for account in User.objects.all():
            account.username = "prior-" + account.username
            account.save(update_fields=["username"])
    case = ProcurementJourney()
    # Invoke the same public-form journey without TestCase transaction rollback.
    case.journey("fr" if restore else "en", "en" if restore else "fr")
    assert Case.objects.filter(status="closed").count() == (2 if restore else 1)
    if not restore:
        call_command("backup", str(folder / "snapshot.sqlite3"))
    connection.close()
    print("Verified", settings.LOCAL_DIR.name)


if __name__ == "__main__":
    import subprocess

    if len(sys.argv) == 1:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in ("original", "restored"):
                destination = root / mode
                destination.mkdir(mode=0o700)
                if mode == "restored":
                    shutil.copyfile(root / "snapshot.sqlite3", destination / "db.sqlite3")
                environment = dict(
                    os.environ,
                    APA_ENV="local",
                    APA_DATA=str(destination),
                    DJANGO_SETTINGS_MODULE="config.settings",
                )
                environment.pop("PGDATABASE", None)
                environment.pop("APA_CLAMDSCAN", None)
                environment.pop("APA_CLAMD_SOCKET", None)
                subprocess.run(
                    [sys.executable, "-m", "qa.recovery", mode], env=environment, check=True
                )
    else:
        if (
            len(sys.argv) != 2
            or sys.argv[1] not in ("original", "restored")
            or os.getenv("PGDATABASE")
            or os.getenv("APA_ENV") != "local"
            or Path(os.environ["APA_DATA"]).name != sys.argv[1]
            or os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings"
        ):
            raise SystemExit("Run python -m qa.recovery on its own")
        django.setup()
        exercise(sys.argv[1] == "restored", Path(os.environ["APA_DATA"]).parent)
