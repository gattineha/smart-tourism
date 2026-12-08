import tempfile
from io import StringIO
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .forecasting import (evaluate, forecast_destination, month_from_index, month_index,
                          moving_average, seasonal_mean, seasonal_naive)
from .management.commands.seed_demo_popularity import last_full_month
from .models import Category, Destination, PopularityRecord

PATTERN = [100, 120, 140, 200, 260, 300, 280, 220, 160, 130, 110, 100]


def make_destination(name="Lonavala"):
    category, _ = Category.objects.get_or_create(name="Hill Station")
    return Destination.objects.create(
        name=name, district="Pune", category=category, description="Test place",
        transport_cost=600, stay_cost_per_day=1200, food_cost_per_day=500, activity_cost=400,
        best_months="6,7,8,9,10,11,12", is_active=True,
    )


def make_series(destination, months, start_year=2024, skip=None, simulated=False):
    """Seasonal numbers for consecutive months starting in January of start_year."""
    first = month_index(start_year, 1)
    for i in range(months):
        if i == skip:
            continue
        year, month = month_from_index(first + i)
        PopularityRecord.objects.create(destination=destination, year=year, month=month,
                                        visitors=PATTERN[i % 12], source="Test data",
                                        is_simulated=simulated)


class ForecastMethodTests(SimpleTestCase):
    def test_moving_average_of_a_flat_series(self):
        self.assertEqual(moving_average([100] * 12, 3), [100, 100, 100])

    def test_moving_average_uses_the_last_three_values(self):
        self.assertEqual(moving_average([1, 1, 1, 10, 20, 30], 2), [20, 20])

    def test_seasonal_naive_repeats_last_year(self):
        self.assertEqual(seasonal_naive(list(range(1, 13)) * 2, 3), [1, 2, 3])

    def test_seasonal_mean_averages_the_same_month(self):
        values = list(range(10, 130, 10)) + list(range(20, 140, 10))
        self.assertEqual(seasonal_mean(values, 2), [15, 25])

    def test_month_index_round_trip(self):
        for year, month in [(2025, 1), (2025, 12), (2026, 7)]:
            self.assertEqual(month_from_index(month_index(year, month)), (year, month))

    def test_seasonal_methods_win_on_a_seasonal_series(self):
        rows = evaluate(PATTERN * 3)
        self.assertIn(rows[0]["key"], ("seasonal_naive", "seasonal_mean"))
        self.assertEqual(rows[0]["mae"], 0)
        moving = next(r for r in rows if r["key"] == "moving_average")
        self.assertGreater(moving["mae"], 0)


class ForecastDestinationTests(TestCase):
    def setUp(self):
        self.place = make_destination()

    def test_too_little_data_gives_no_forecast(self):
        make_series(self.place, 12)
        result = forecast_destination(self.place)
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual((result["have"], result["need"]), (12, 24))

    def test_missing_months_give_no_forecast(self):
        make_series(self.place, 30, skip=10)
        self.assertEqual(forecast_destination(self.place)["status"], "gaps")

    def test_forecast_months_roll_over_the_year_end(self):
        make_series(self.place, 36)                      # January 2024 to December 2026
        result = forecast_destination(self.place)
        self.assertEqual(result["status"], "ok")
        self.assertEqual([(f["year"], f["month"]) for f in result["forecast"]],
                         [(2027, 1), (2027, 2), (2027, 3)])
        self.assertEqual([f["visitors"] for f in result["forecast"]], [100, 120, 140])

    def test_simulated_data_is_reported(self):
        make_series(self.place, 36, simulated=True)
        self.assertTrue(forecast_destination(self.place)["simulated"])


class TrendsViewTests(TestCase):
    def setUp(self):
        self.place = make_destination()
        User.objects.create_user("boss", password="pass12345", is_staff=True)
        User.objects.create_user("alice", password="pass12345")

    def test_anonymous_visitors_are_redirected(self):
        self.assertEqual(self.client.get(reverse("trends")).status_code, 302)

    def test_normal_users_are_redirected(self):
        self.client.login(username="alice", password="pass12345")
        self.assertEqual(self.client.get(reverse("trends")).status_code, 302)

    def test_staff_sees_a_not_enough_data_message(self):
        make_series(self.place, 12)
        self.client.login(username="boss", password="pass12345")
        self.assertContains(self.client.get(reverse("trends")), "Not enough data")

    def test_staff_sees_the_forecast_when_there_is_enough_data(self):
        make_series(self.place, 36)
        self.client.login(username="boss", password="pass12345")
        response = self.client.get(reverse("trends"))
        self.assertContains(response, "Baseline forecast for Lonavala")
        self.assertContains(response, "Jan 2027")


class DataCommandTests(TestCase):
    def setUp(self):
        self.a = make_destination("Lonavala")
        self.b = make_destination("Alibaug")

    def run_command(self, *args):
        out = StringIO()
        call_command(*args, stdout=out)
        return out.getvalue()

    def test_demo_data_is_created_and_flagged_as_simulated(self):
        self.run_command("seed_demo_popularity")
        self.assertEqual(PopularityRecord.objects.count(), 72)
        self.assertFalse(PopularityRecord.objects.filter(is_simulated=False).exists())
        self.assertEqual(forecast_destination(self.a)["status"], "ok")

    def test_running_the_demo_command_twice_makes_no_duplicates(self):
        self.run_command("seed_demo_popularity")
        self.run_command("seed_demo_popularity")
        self.assertEqual(PopularityRecord.objects.count(), 72)

    def test_demo_data_never_overwrites_a_real_record(self):
        year, month = last_full_month()
        PopularityRecord.objects.create(destination=self.a, year=year, month=month,
                                        visitors=5, source="Official report", is_simulated=False)
        self.run_command("seed_demo_popularity")
        record = PopularityRecord.objects.get(destination=self.a, year=year, month=month)
        self.assertEqual((record.visitors, record.is_simulated), (5, False))

    def test_clear_removes_only_simulated_records(self):
        PopularityRecord.objects.create(destination=self.a, year=2000, month=1,
                                        visitors=1, source="Official report", is_simulated=False)
        self.run_command("seed_demo_popularity")
        self.run_command("seed_demo_popularity", "--clear")
        self.assertEqual(PopularityRecord.objects.count(), 1)
        self.assertFalse(PopularityRecord.objects.get().is_simulated)

    def write_csv(self, folder, text):
        path = Path(folder) / "visitors.csv"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_import_saves_good_rows_and_skips_bad_ones(self):
        text = ("destination,year,month,visitors,source\n"
                "Lonavala,2025,1,12000,Tourism report\n"
                "Lonavala,2025,2,9000,Tourism report\n"
                "Nowhere,2025,3,100,Tourism report\n"
                "Lonavala,2025,13,100,Tourism report\n")
        with tempfile.TemporaryDirectory() as folder:
            output = self.run_command("import_popularity", self.write_csv(folder, text))
        self.assertEqual(PopularityRecord.objects.filter(destination=self.a).count(), 2)
        self.assertIn("Skipped 2 row(s)", output)
        self.assertFalse(PopularityRecord.objects.filter(is_simulated=True).exists())

    def test_a_real_import_replaces_a_simulated_figure(self):
        PopularityRecord.objects.create(destination=self.a, year=2025, month=1, visitors=1,
                                        source="Simulated", is_simulated=True)
        text = "destination,year,month,visitors,source\nLonavala,2025,1,12000,Tourism report\n"
        with tempfile.TemporaryDirectory() as folder:
            self.run_command("import_popularity", self.write_csv(folder, text))
        record = PopularityRecord.objects.get(destination=self.a, year=2025, month=1)
        self.assertEqual((record.visitors, record.is_simulated), (12000, False))