import time

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections

from announcements.sending import send_waiting


class Command(BaseCommand):
    help = "Send waiting announcement emails (within the daily limit). --loop keeps running (the mailer service)."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--every", type=int, default=20, help="Seconds between checks with --loop.")

    def handle(self, *args, loop=False, every=20, **opts):
        while True:
            try:
                n = send_waiting()
                if n:
                    self.stdout.write(f"Sent {n} announcement email(s).")
            except DatabaseError as e:  # e.g. app still migrating at start-up
                if not loop:
                    raise
                self.stderr.write(f"Database error, retrying: {e}")
            if not loop:
                break
            close_old_connections()     # long-running: don't hold a stale connection between rounds
            time.sleep(every)
