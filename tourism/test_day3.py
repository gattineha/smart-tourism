from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Activity, Category, Destination, ItineraryItem, Preference, Trip
from .services import (cost_breakdown, haversine_km, recommend_destinations,
                       suggest_itinerary, transport_cost)

LONAVALA = (Decimal("18.7481"), Decimal("73.4072"))
PUNE_POINT = (Decimal("18.5204"), Decimal("73.8567"))


def make_place(category, name="Lonavala", coords=LONAVALA, **overrides):
    """A destination whose cost for 2 days is 600 + 2*(1200+500) + 400 = 4400."""
    values = dict(
        name=name, district="Pune", category=category, description="Test place",
        min_days=1, max_days=3,
        transport_cost=600, stay_cost_per_day=1200, food_cost_per_day=500, activity_cost=400,
        best_months="6,7,8,9,10,11,12", is_active=True,
        latitude=coords[0], longitude=coords[1],
    )
    values.update(overrides)
    return Destination.objects.create(**values)


class DistanceAndTransportTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Hill Station")
        self.place = make_place(self.category)

    def test_haversine_pune_to_mumbai(self):
        km = haversine_km(18.5204, 73.8567, 19.0760, 72.8777)
        self.assertAlmostEqual(km, 120, delta=6)

    def test_same_point_is_zero_distance(self):
        self.assertAlmostEqual(haversine_km(18.5, 73.8, 18.5, 73.8), 0)

    def test_no_start_city_uses_the_stored_average_cost(self):
        self.assertEqual(transport_cost(self.place), 600)

    def test_place_without_coordinates_uses_the_stored_cost(self):
        nowhere = make_place(self.category, "No Coordinates", latitude=None, longitude=None)
        self.assertEqual(transport_cost(nowhere, 1, "Nagpur", "bus"), 600)

    def test_farther_start_city_costs_more(self):
        near = transport_cost(self.place, 1, "Pune", "bus")
        far = transport_cost(self.place, 1, "Nagpur", "bus")
        self.assertLess(near, far)

    def test_train_is_cheaper_than_bus(self):
        self.assertLess(transport_cost(self.place, 1, "Nagpur", "train"),
                        transport_cost(self.place, 1, "Nagpur", "bus"))

    def test_car_cost_is_shared_between_travellers(self):
        solo = transport_cost(self.place, 1, "Nagpur", "car")
        four = transport_cost(self.place, 4, "Nagpur", "car")
        self.assertLess(four, solo)

    def test_short_trips_have_a_minimum_fare(self):
        close = make_place(self.category, "Next Door", coords=PUNE_POINT)
        self.assertEqual(transport_cost(close, 1, "Pune", "bus"), 150)

    def test_recommendation_uses_the_start_city(self):
        pune = recommend_destinations(budget=100000, days=2, month=11, interest_ids=[],
                                      start_city="Pune")[0]
        nagpur = recommend_destinations(budget=100000, days=2, month=11, interest_ids=[],
                                        start_city="Nagpur")[0]
        self.assertLess(pune["cost_per_person"], nagpur["cost_per_person"])
        self.assertIsNotNone(pune["distance_km"])


class BreakdownTests(TestCase):
    def test_selected_activities_replace_the_average_activity_cost(self):
        place = make_place(Category.objects.create(name="Hill Station"))
        self.assertEqual(cost_breakdown(place, 2, 1)["activities"], 400)
        self.assertEqual(cost_breakdown(place, 2, 1, activities_cost=100)["activities"], 100)


class ItineraryGeneratorTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Hill Station")
        self.place = make_place(self.category)
        for name, hours in (("Big", 3), ("Medium", 2), ("Small", 2)):
            Activity.objects.create(destination=self.place, name=name, duration_hours=hours)

    def test_days_never_exceed_the_hour_limit(self):
        plan, _ = suggest_itinerary(list(self.place.activities.all()), days=2, hours_per_day=5)
        for activities in plan.values():
            self.assertLessEqual(sum(float(a.duration_hours) for a in activities), 5)

    def test_every_activity_is_used_once_or_left_over(self):
        plan, left = suggest_itinerary(list(self.place.activities.all()), days=2, hours_per_day=5)
        placed = [a for activities in plan.values() for a in activities]
        self.assertEqual(len(placed) + len(left), 3)
        self.assertEqual(len({a.id for a in placed}), len(placed))

    def test_an_activity_longer_than_a_day_is_left_over(self):
        Activity.objects.create(destination=self.place, name="Long trek", duration_hours=8)
        _, left = suggest_itinerary(list(self.place.activities.all()), days=2, hours_per_day=6)
        self.assertIn("Long trek", [a.name for a in left])

    def test_stops_per_day_are_limited(self):
        other = make_place(self.category, "Many Stops")
        for i in range(5):
            Activity.objects.create(destination=other, name=f"Stop {i}", duration_hours=1)
        plan, left = suggest_itinerary(list(other.activities.all()), days=2, hours_per_day=10, max_per_day=2)
        self.assertTrue(all(len(v) <= 2 for v in plan.values()))
        self.assertEqual(len(left), 1)


class PlannerViewTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Hill Station")
        self.place = make_place(self.category)
        self.other_place = make_place(self.category, "Alibaug")
        self.act1 = Activity.objects.create(destination=self.place, name="Bhushi Dam", cost=0, duration_hours=2)
        self.act2 = Activity.objects.create(destination=self.place, name="Karla Caves", cost=100, duration_hours=3)
        self.foreign = Activity.objects.create(destination=self.other_place, name="Kolaba Fort", cost=50)
        self.alice = User.objects.create_user("alice", password="pass12345")
        self.bob = User.objects.create_user("bob", password="pass12345")

    def save_trip(self, **extra):
        data = {"days": 2, "people": 1, "start": "", "mode": "bus", "date": "", "hours": 6,
                "a_1_1": str(self.act1.id), "n_1_1": "Start early",
                "a_2_1": str(self.act2.id), "save": "1"}
        data.update(extra)
        return self.client.post(reverse("plan_trip", args=[self.place.pk]), data)

    def test_plan_page_requires_login(self):
        response = self.client.get(reverse("plan_trip", args=[self.place.pk]))
        self.assertEqual(response.status_code, 302)

    def test_saving_a_trip_creates_the_itinerary_items(self):
        self.client.login(username="alice", password="pass12345")
        self.save_trip()
        trip = Trip.objects.get()
        self.assertEqual(trip.items.count(), 2)
        first = trip.items.first()
        self.assertEqual((first.day_number, first.sequence_no, first.notes), (1, 1, "Start early"))
        # 600 transport + 2 * (1200 + 500) + 100 chosen activities
        self.assertEqual(float(trip.total_cost), 4100)

    def test_activities_from_another_destination_are_ignored(self):
        self.client.login(username="alice", password="pass12345")
        self.save_trip(a_1_1=str(self.foreign.id), n_1_1="", a_2_1="")
        trip = Trip.objects.get()
        self.assertEqual(trip.items.count(), 0)

    def test_suggest_button_does_not_save_a_trip(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.post(reverse("plan_trip", args=[self.place.pk]),
                                    {"days": 2, "people": 1, "start": "", "mode": "bus", "hours": 6, "suggest": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Trip.objects.count(), 0)

    def test_cost_reflects_the_start_city(self):
        self.client.login(username="alice", password="pass12345")
        self.save_trip(start="Nagpur")
        trip = Trip.objects.get()
        self.assertEqual(trip.start_city, "Nagpur")
        self.assertGreater(float(trip.total_cost), 4100)

    def test_other_users_cannot_edit_or_delete_a_trip(self):
        trip = Trip.objects.create(user=self.alice, destination=self.place, days=2, people=1, total_cost=4400)
        self.client.login(username="bob", password="pass12345")
        self.assertEqual(self.client.get(reverse("trip_edit", args=[trip.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("trip_delete", args=[trip.pk])).status_code, 404)
        self.assertTrue(Trip.objects.filter(pk=trip.pk).exists())

    def test_trip_page_lists_the_itinerary(self):
        self.client.login(username="alice", password="pass12345")
        self.save_trip()
        trip = Trip.objects.get()
        response = self.client.get(reverse("trip_detail", args=[trip.pk]))
        self.assertContains(response, "Bhushi Dam")
        self.assertContains(response, "Start early")


class PreferencesAndRegistrationTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Hill Station")
        self.alice = User.objects.create_user("alice", password="pass12345")

    def test_preferences_page_saves_the_start_city(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.post(reverse("preferences"), {
            "budget": 9000, "days": 3, "travel_month": 11, "start_city": "Pune",
            "travel_mode": "train", "interests": [self.category.pk],
        })
        self.assertEqual(response.status_code, 302)
        pref = Preference.objects.get(user=self.alice)
        self.assertEqual((pref.start_city, pref.travel_mode), ("Pune", "train"))
        self.assertEqual(pref.interests.count(), 1)

    def test_preferences_with_a_tiny_budget_are_rejected(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.post(reverse("preferences"), {
            "budget": 100, "days": 3, "travel_month": 11, "start_city": "", "travel_mode": "bus",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Preference.objects.count(), 0)

    def register(self, **overrides):
        data = {"username": "newuser", "first_name": "New User", "email": "new@example.com",
                "password1": "Str0ng-Pass-123", "password2": "Str0ng-Pass-123"}
        data.update(overrides)
        return self.client.post(reverse("register"), data)

    def test_registration_saves_name_and_email(self):
        self.register()
        user = User.objects.get(username="newuser")
        self.assertEqual((user.first_name, user.email), ("New User", "new@example.com"))

    def test_registration_needs_an_email(self):
        self.register(email="")
        self.assertFalse(User.objects.filter(username="newuser").exists())

    def test_duplicate_email_is_rejected(self):
        self.register()
        self.client.logout()
        self.register(username="second", email="NEW@example.com")
        self.assertFalse(User.objects.filter(username="second").exists())