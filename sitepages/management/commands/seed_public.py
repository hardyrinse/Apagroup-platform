from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import transaction

from sitepages.seeds import seed


class Command(BaseCommand):
    help = "Insert missing directory, geography and section seeds without replacing edits"

    @transaction.atomic
    def handle(self, **options):
        seed(apps, "default")
