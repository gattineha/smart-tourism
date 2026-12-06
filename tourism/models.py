from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Category(models.Model):
    name = models.CharField(max_length=50, unique=True)

    class Meta:
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Destination(models.Model):
    name = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="destinations")
    description = models.TextField()
    min_days = models.PositiveIntegerField(default=1)
    max_days = models.PositiveIntegerField(default=3)

    # All costs are estimates, per person, in rupees
    transport_cost = models.DecimalField(max_digits=8, decimal_places=2, help_text="Round trip, per person")
    stay_cost_per_day = models.DecimalField(max_digits=8, decimal_places=2, help_text="Per person per day")
    food_cost_per_day = models.DecimalField(max_digits=8, decimal_places=2, help_text="Per person per day")
    activity_cost = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text="Total, per person")

    best_months = models.CharField(max_length=60, help_text="Month numbers separated by commas, e.g. 10,11,12,1,2")
    image_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)

    # NEW: from the ERD (source_note) and for distance calculations (coordinates)
    source_note = models.CharField(max_length=200, blank=True,
                                   help_text="Where the cost and season figures come from")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    def __str__(self):
        return self.name

    def best_months_list(self):
        return [int(m) for m in self.best_months.split(",") if m.strip().isdigit()]

    def estimated_cost(self, days, people=1):
        per_person = self.transport_cost + days * (self.stay_cost_per_day + self.food_cost_per_day) + self.activity_cost
        return per_person * people


# NEW: Activity (ERD: Destination offers Activity)
class Activity(models.Model):
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, related_name="activities")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    cost = models.DecimalField(max_digits=8, decimal_places=2, default=0,
                               help_text="Entry fee or price per person (Rs)")
    duration_hours = models.DecimalField(max_digits=3, decimal_places=1, default=2,
                                         help_text="Typical time needed, in hours")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "activities"
        unique_together = ("destination", "name")
        ordering = ["destination", "name"]

    def __str__(self):
        return f"{self.name} ({self.destination.name})"


class Preference(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    budget = models.PositiveIntegerField(help_text="Budget per person in rupees")
    days = models.PositiveIntegerField()
    interests = models.ManyToManyField(Category, blank=True)
    travel_month = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    start_city = models.CharField(max_length=40, blank=True)          # NEW

    def __str__(self):
        return f"Preferences of {self.user.username}"


class Trip(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="trips")
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE)
    days = models.PositiveIntegerField()
    people = models.PositiveIntegerField(default=1)
    total_cost = models.DecimalField(max_digits=10, decimal_places=2)
    start_date = models.DateField(null=True, blank=True)              # NEW
    created_at = models.DateTimeField(auto_now_add=True)

    def per_person_cost(self):
        return self.total_cost / self.people

    def __str__(self):
        return f"{self.user.username} - {self.destination.name}"


class TripDay(models.Model):
    """Old free-text itinerary. It stays until Day 3 replaces it with ItineraryItem."""
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="trip_days")
    day_number = models.PositiveIntegerField()
    plan_text = models.TextField()

    class Meta:
        ordering = ["day_number"]

    def __str__(self):
        return f"Day {self.day_number} of {self.trip}"


# NEW: Itinerary_item (ERD: Trip contains Itinerary_item, Itinerary_item includes Activity)
class ItineraryItem(models.Model):
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="items")
    activity = models.ForeignKey(Activity, on_delete=models.SET_NULL, null=True, blank=True)
    day_number = models.PositiveIntegerField()
    sequence_no = models.PositiveIntegerField(default=1)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["day_number", "sequence_no"]

    def __str__(self):
        return f"Day {self.day_number} #{self.sequence_no} of {self.trip}"


class Review(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "destination")  # one review per user per destination

    def __str__(self):
        return f"{self.destination.name}: {self.rating}/5"


# NEW: monthly visitor history, used on Day 4 for trends and the baseline forecast
class PopularityRecord(models.Model):
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, related_name="popularity")
    year = models.PositiveIntegerField()
    month = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    visitors = models.PositiveIntegerField()
    source = models.CharField(max_length=200, help_text="Where this figure comes from")
    is_simulated = models.BooleanField(default=False,
                                       help_text="Tick if this is demonstration data, not an official figure")

    class Meta:
        unique_together = ("destination", "year", "month")
        ordering = ["destination", "year", "month"]

    def __str__(self):
        return f"{self.destination.name} {self.month}/{self.year}: {self.visitors}"