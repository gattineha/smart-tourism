import datetime
import random

from django.core.management.base import BaseCommand

from tourism.models import Destination, PopularityRecord

MONTHS = 36
SOURCE = "Simulated demonstration data (not an official figure)"


def last_full_month(today=None):
    """Year and month of the last completed month."""
    today = today or datetime.date.today()
    previous = today.replace(day=1) - datetime.timedelta(days=1)
    return previous.year, previous.month


class Command(BaseCommand):
    help = "Creates 36 months of SIMULATED visitor numbers for demonstration. They are flagged as simulated."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Delete the simulated records only")

    def handle(self, *args, **options):
        if options["clear"]:
            deleted, _ = PopularityRecord.objects.filter(is_simulated=True).delete()
            self.stdout.write(self.style.SUCCESS(f"Deleted {deleted} simulated record(s). Real records were kept."))
            return

        end_year, end_month = last_full_month()
        end_index = end_year * 12 + (end_month - 1)
        created = 0

        for destination in Destination.objects.filter(is_active=True):
            rng = random.Random(destination.pk)          # the same numbers every time
            base = rng.randint(4000, 20000)
            best_months = destination.best_months_list()

            for i in range(MONTHS):
                index = end_index - (MONTHS - 1) + i
                year, month = index // 12, index % 12 + 1
                season = 1.45 if month in best_months else 0.75
                growth = 1 + 0.04 * (i / 12)              # about 4 percent growth a year
                noise = rng.uniform(0.92, 1.08)
                visitors = int(base * season * growth * noise)

                # get_or_create: a real record is never overwritten by a simulated one
                _, was_created = PopularityRecord.objects.get_or_create(
                    destination=destination, year=year, month=month,
                    defaults={"visitors": visitors, "source": SOURCE, "is_simulated": True},
                )
                created += int(was_created)

        self.stdout.write(self.style.SUCCESS(f"Done: {created} new simulated record(s) created."))