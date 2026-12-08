import csv

from django.core.management.base import BaseCommand, CommandError

from tourism.models import Destination, PopularityRecord


class Command(BaseCommand):
    help = "Imports REAL monthly visitor numbers from a CSV file with the columns: destination,year,month,visitors,source"

    def add_arguments(self, parser):
        parser.add_argument("csv_path", help="Path of the CSV file")

    def handle(self, *args, **options):
        try:
            file = open(options["csv_path"], newline="", encoding="utf-8-sig")
        except OSError as error:
            raise CommandError(f"Cannot open the file: {error}")

        saved = 0
        skipped = []
        with file:
            for line, row in enumerate(csv.DictReader(file), start=2):
                try:
                    destination = Destination.objects.get(name=row["destination"].strip())
                    year = int(row["year"])
                    month = int(row["month"])
                    visitors = int(row["visitors"])
                    if not (1 <= month <= 12 and year >= 1900 and visitors >= 0):
                        raise ValueError("a number is out of range")
                    source = (row.get("source") or "").strip() or "Imported from CSV"
                except (KeyError, ValueError, Destination.DoesNotExist) as error:
                    skipped.append(f"  line {line}: {error}")
                    continue

                # A real figure replaces a simulated one for the same month
                PopularityRecord.objects.update_or_create(
                    destination=destination, year=year, month=month,
                    defaults={"visitors": visitors, "source": source, "is_simulated": False},
                )
                saved += 1

        self.stdout.write(self.style.SUCCESS(f"Saved {saved} record(s)."))
        if skipped:
            self.stdout.write(self.style.WARNING(f"Skipped {len(skipped)} row(s):"))
            for message in skipped:
                self.stdout.write(message)