from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Category, Destination, Trip


class FeedbackLinkTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Hill Station")
        self.place = Destination.objects.create(
            name="Lonavala", district="Pune", category=category, description="Test place",
            transport_cost=600, stay_cost_per_day=1200, food_cost_per_day=500, activity_cost=400,
            best_months="11", is_active=True,
        )
        self.user = User.objects.create_user("alice", password="pass12345")
        self.trip = Trip.objects.create(user=self.user, destination=self.place,
                                        days=2, people=1, total_cost=4400)

    def test_trip_page_links_to_the_review_section(self):
        self.client.login(username="alice", password="pass12345")
        response = self.client.get(reverse("trip_detail", args=[self.trip.pk]))
        link = reverse("destination_detail", args=[self.place.pk]) + "#reviews"
        self.assertContains(response, link)

    def test_destination_page_has_the_review_anchor(self):
        response = self.client.get(reverse("destination_detail", args=[self.place.pk]))
        self.assertContains(response, 'id="reviews"')