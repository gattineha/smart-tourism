from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from .models import Activity, Category, Destination, Review, Trip
from .services import (
    bayesian_rating,
    cost_breakdown,
    normalize_weights,
    recommend_destinations,
)


def make_destination(category, name="Lonavala", **overrides):
    """Creates a destination with sensible defaults. Cost for 2 days = 4400."""
    values = dict(
        name=name, district="Pune", category=category, description="Test place",
        min_days=1, max_days=3,
        transport_cost=600, stay_cost_per_day=1200, food_cost_per_day=500, activity_cost=400,
        best_months="6,7,8,9,10,11,12", is_active=True,
    )
    values.update(overrides)
    return Destination.objects.create(**values)


class ScoringMathTests(TestCase):
    def test_weights_add_up_to_one(self):
        w = normalize_weights({"interest": 8, "budget": 6, "duration": 3, "season": 3, "rating": 2})
        self.assertAlmostEqual(sum(w.values()), 1.0)
        self.assertAlmostEqual(w["interest"], 8 / 22)

    def test_all_zero_sliders_fall_back_to_defaults(self):
        w = normalize_weights({"interest": 0, "budget": 0, "duration": 0, "season": 0, "rating": 0})
        self.assertAlmostEqual(sum(w.values()), 1.0)
        self.assertGreater(w["interest"], 0)

    def test_negative_and_invalid_values_are_handled(self):
        w = normalize_weights({"interest": -5, "budget": "abc"})
        self.assertEqual(w["interest"], 0)
        self.assertAlmostEqual(sum(w.values()), 1.0)

    def test_bayesian_rating_with_no_reviews_equals_the_mean(self):
        self.assertEqual(bayesian_rating(0, 0, 3.8), 3.8)

    def test_few_reviews_are_pulled_towards_the_mean(self):
        one_review = bayesian_rating(1, 5, 3.5)        # (5*3.5 + 5) / 6 = 3.75
        many_reviews = bayesian_rating(50, 250, 3.5)   # close to the real 5.0
        self.assertAlmostEqual(one_review, 3.75)
        self.assertLess(one_review, many_reviews)


class CostTests(TestCase):
    def setUp(self):
        self.destination = make_destination(Category.objects.create(name="Hill Station"))

    def test_estimated_cost_formula(self):
        # 600 + 2 * (1200 + 500) + 400
        self.assertEqual(self.destination.estimated_cost(2), 4400)

    def test_breakdown_adds_up(self):
        b = cost_breakdown(self.destination, days=2, people=3)
        self.assertEqual(b["per_person"], 4400)
        self.assertEqual(b["total"], 13200)
        self.assertEqual(b["transport"] + b["stay"] + b["food"] + b["activities"], b["per_person"])


class RecommendationTests(TestCase):
    def setUp(self):
        self.hill = Category.objects.create(name="Hill Station")
        self.beach = Category.objects.create(name="Beach")
        # 2 days: 300 + 2*(800+300) + 100 = 2600
        make_destination(self.hill, "Cheap Hill", transport_cost=300, stay_cost_per_day=800,
                         food_cost_per_day=300, activity_cost=100)
        # 2 days: 1500 + 2*(3000+1000) + 500 = 10000
        make_destination(self.hill, "Pricey Hill", transport_cost=1500, stay_cost_per_day=3000,
                         food_cost_per_day=1000, activity_cost=500)
        # needs at least 3 days
        make_destination(self.beach, "Long Beach", min_days=3, max_days=5)

    def names(self, **kwargs):
        return [r["destination"].name for r in recommend_destinations(**kwargs)]

    def test_places_over_budget_are_removed(self):
        self.assertEqual(self.names(budget=5000, days=2, month=11, interest_ids=[]), ["Cheap Hill"])

    def test_places_needing_more_days_are_removed(self):
        names = self.names(budget=50000, days=2, month=11, interest_ids=[])
        self.assertEqual(set(names), {"Cheap Hill", "Pricey Hill"})

    def test_only_chosen_interests_are_shown(self):
        names = self.names(budget=50000, days=3, month=11, interest_ids=[self.beach.id])
        self.assertEqual(names, ["Long Beach"])

    def test_cheaper_place_ranks_higher_when_all_else_is_equal(self):
        names = self.names(budget=20000, days=2, month=11, interest_ids=[])
        self.assertEqual(names, ["Cheap Hill", "Pricey Hill"])

    def test_breakdown_points_add_up_to_the_score(self):
        for r in recommend_destinations(budget=20000, days=2, month=11, interest_ids=[]):
            self.assertAlmostEqual(sum(p["points"] for p in r["parts"]), r["score"], delta=0.5)


class WeightTests(TestCase):
    def setUp(self):
        hill = Category.objects.create(name="Hill Station")
        make_destination(hill, "Cheap Off-Season", transport_cost=300, stay_cost_per_day=800,
                         food_cost_per_day=300, activity_cost=100, best_months="1,2")
        make_destination(hill, "Pricey In-Season", transport_cost=1500, stay_cost_per_day=3000,
                         food_cost_per_day=1000, activity_cost=500, best_months="11")

    def first_place(self, importance):
        results = recommend_destinations(budget=20000, days=2, month=11,
                                         interest_ids=[], importance=importance)
        return results[0]["destination"].name

    def test_budget_only_weights_prefer_the_cheap_place(self):
        weights = {"interest": 0, "budget": 10, "duration": 0, "season": 0, "rating": 0}
        self.assertEqual(self.first_place(weights), "Cheap Off-Season")

    def test_season_only_weights_prefer_the_in_season_place(self):
        weights = {"interest": 0, "budget": 0, "duration": 0, "season": 10, "rating": 0}
        self.assertEqual(self.first_place(weights), "Pricey In-Season")

    def test_rating_only_weights_rank_by_fair_rating(self):
        category = Category.objects.get(name="Hill Station")
        good = make_destination(category, "Well Reviewed")
        none = make_destination(category, "No Reviews")
        bad = make_destination(category, "Badly Reviewed")
        for i in range(5):
            Review.objects.create(user=User.objects.create_user(f"fan{i}", password="x12345678"),
                                  destination=good, rating=5)
            Review.objects.create(user=User.objects.create_user(f"critic{i}", password="x12345678"),
                                  destination=bad, rating=1)

        weights = {"interest": 0, "budget": 0, "duration": 0, "season": 0, "rating": 10}
        results = recommend_destinations(budget=20000, days=2, month=11,
                                         interest_ids=[], importance=weights, limit=10)
        names = [r["destination"].name for r in results
                 if r["destination"].name in ("Well Reviewed", "No Reviews", "Badly Reviewed")]
        self.assertEqual(names, ["Well Reviewed", "No Reviews", "Badly Reviewed"])


class AccessTests(TestCase):
    def setUp(self):
        self.hill = Category.objects.create(name="Hill Station")
        self.destination = make_destination(self.hill)
        self.alice = User.objects.create_user("alice", password="pass12345")
        self.bob = User.objects.create_user("bob", password="pass12345")
        self.staff = User.objects.create_user("boss", password="pass12345", is_staff=True)
        self.trip = Trip.objects.create(user=self.alice, destination=self.destination,
                                        days=2, people=1, total_cost=4400)

    def test_recommend_requires_login(self):
        response = self.client.get(reverse("recommend"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    def test_owner_can_open_own_trip(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.get(reverse("trip_detail", args=[self.trip.pk]))
        self.assertEqual(response.status_code, 200)

    def test_other_user_cannot_open_someone_elses_trip(self):
        self.client.login(username="bob", password="pass12345")
        response = self.client.get(reverse("trip_detail", args=[self.trip.pk]))
        self.assertEqual(response.status_code, 404)

    def test_dashboard_blocks_normal_users(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)

    def test_dashboard_opens_for_staff(self):
        self.client.login(username="boss", password="pass12345")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

    def test_a_user_has_only_one_review_per_destination(self):
        self.client.login(username="alice", password="pass12345")
        url = reverse("review_submit", args=[self.destination.pk])
        self.client.post(url, {"rating": 5, "comment": "Great"})
        self.client.post(url, {"rating": 3, "comment": "Okay"})
        reviews = Review.objects.filter(user=self.alice)
        self.assertEqual(reviews.count(), 1)
        self.assertEqual(reviews.first().rating, 3)

    def test_invalid_rating_is_rejected(self):
        self.client.login(username="alice", password="pass12345")
        self.client.post(reverse("review_submit", args=[self.destination.pk]), {"rating": 9})
        self.assertEqual(Review.objects.count(), 0)

    def test_registration_stores_a_hashed_password(self):
        self.client.post(reverse("register"), {
            "username": "newuser", "first_name": "New User", "email": "new@example.com",
            "password1": "Str0ng-Pass-123", "password2": "Str0ng-Pass-123",
        })
        user = User.objects.get(username="newuser")
        self.assertNotIn("Str0ng-Pass-123", user.password)
        self.assertTrue(user.check_password("Str0ng-Pass-123"))

    def test_recommendation_form_returns_matching_places(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.post(reverse("recommend"), {
            "budget": 9000, "days": 2, "people": 2, "travel_month": 11,
            "interests": [self.hill.pk],
            "w_interest": 8, "w_budget": 6, "w_duration": 3, "w_season": 3, "w_rating": 2,
        })
        self.assertContains(response, "Lonavala")


class ActivityTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Hill Station")
        self.destination = make_destination(self.category)

    def test_activities_are_linked_to_their_destination(self):
        Activity.objects.create(destination=self.destination, name="Bhushi Dam", cost=0, duration_hours=2)
        Activity.objects.create(destination=self.destination, name="Lohagad Fort trek", cost=0, duration_hours=3)
        self.assertEqual(self.destination.activities.count(), 2)

    def test_same_activity_cannot_be_added_twice_to_a_destination(self):
        Activity.objects.create(destination=self.destination, name="Bhushi Dam")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Activity.objects.create(destination=self.destination, name="Bhushi Dam")

    def test_activities_show_on_the_destination_page(self):
        Activity.objects.create(destination=self.destination, name="Bhushi Dam",
                                description="Stepped dam", cost=0, duration_hours=2)
        response = self.client.get(reverse("destination_detail", args=[self.destination.pk]))
        self.assertContains(response, "Bhushi Dam")

    def test_deactivated_destination_is_hidden_from_the_public_list(self):
        make_destination(self.category, "Shown Bay")
        make_destination(self.category, "Hidden Bay", is_active=False)
        response = self.client.get(reverse("destination_list"))
        self.assertContains(response, "Shown Bay")
        self.assertNotContains(response, "Hidden Bay")