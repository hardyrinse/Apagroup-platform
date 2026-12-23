from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from ...forms import EmailForm
from ...models import STAFF_ROLES
from ...services import invite_staff


class Command(BaseCommand):
    help = "Invite a new APA staff member via the configured email backend."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("role", choices=STAFF_ROLES)
        parser.add_argument("--lang", default="en", choices=["en", "fr"])

    def handle(self, *args, **opts):
        form = EmailForm({"email": opts["email"]}, lang=opts["lang"])
        if not form.is_valid():
            raise CommandError("Invalid email")
        try:
            invite_staff(form.cleaned_data["email"], opts["role"], opts["lang"])
        except (ValidationError, IntegrityError) as exc:
            raise CommandError("Check address and existing accounts.") from exc
        self.stdout.write("Invitation sent via configured email backend.")
