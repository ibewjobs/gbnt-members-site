"""Load the roster CSV (lot, membership, members, date_purchased, ...).

    docker compose exec -T app python manage.py import_roster - < gbnt_roster.csv

Reads from a file path or '-' for standard input (so the file never has to be copied into the
container). Adds new memberships and updates changed ones, matched on membership code.
--replace also deletes memberships missing from the file. Changes made here don't run the
account review; use Admin -> Roster for day-to-day edits."""
import csv
import io
import sys
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import RosterEntry, normalize_lot


class Command(BaseCommand):
    help = "Load the GBNT roster from a CSV file"

    def add_arguments(self, parser):
        parser.add_argument("path", help="CSV file, or - for standard input")
        parser.add_argument("--replace", action="store_true", help="Delete memberships not in the file")

    @transaction.atomic
    def handle(self, path, replace=False, **opts):
        text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8-sig").read()
        rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
        if not rows or not {"lot", "membership", "members"} <= set(rows[0]):
            raise CommandError("Expected a CSV with columns lot, membership, members (and optionally date_purchased)")
        added = updated = unchanged = 0
        seen = set()
        for r in rows:
            code = r["membership"].strip().upper()
            if not code:
                continue
            seen.add(code)
            d = (r.get("date_purchased") or "").strip()
            values = {"lot": normalize_lot(r["lot"]), "members": r["members"].strip(),
                      "date_purchased": date.fromisoformat(d) if d else None}
            obj = RosterEntry.objects.filter(membership=code).first()
            if obj is None:
                RosterEntry.objects.create(membership=code, **values)
                added += 1
            elif any(getattr(obj, k) != v for k, v in values.items()):
                for k, v in values.items():
                    setattr(obj, k, v)
                obj.save()
                updated += 1
            else:
                unchanged += 1
        removed = 0
        if replace:
            removed, _ = RosterEntry.objects.exclude(membership__in=seen).delete()
        self.stdout.write(f"Roster: {added} added, {updated} updated, {unchanged} unchanged, {removed} removed. "
                          f"Total now {RosterEntry.objects.count()}.")
