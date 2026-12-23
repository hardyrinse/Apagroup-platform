import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from operations.scanning import rescan_one
from operations.scheduler import schedule
from operations.services import process_one


class Command(BaseCommand):
    help = "Schedule due reminders and process delivery jobs. Use --watch for continuous polling."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--limit", type=int, default=500)

    def handle(self, *args, **options):
        if options["limit"] < 1:
            raise CommandError("Expected positive batch size")
        while True:
            schedule()
            processed = 0
            while processed < options["limit"] and process_one():
                processed += 1
            scanned = 0
            # Bound scanner time between notification batches.
            while scanned < min(options["limit"], 4) and rescan_one():
                scanned += 1
            self.stdout.write(f"Processed {processed} jobs, attempted {scanned} repeat scans")
            if not options["watch"]:
                break
            close_old_connections()
            if processed < options["limit"] and not scanned:
                time.sleep(30)
