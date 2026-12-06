import datetime
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Destination, ItineraryItem, Preference, Trip
from .services import CITIES, MODES, cost_breakdown, suggest_itinerary, trip_distance_km

SLOTS_PER_DAY = 4


# ---------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------
def _number(value, default, low, high):
    """Turns text into a whole number kept between low and high."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _date(value):
    try:
        return datetime.date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _read_slots(post, days, valid_ids):
    """Reads the stops from the form. Activity ids that do not belong to this destination are ignored."""
    chosen = {}
    for day in range(1, days + 1):
        for slot in range(1, SLOTS_PER_DAY + 1):
            raw = post.get(f"a_{day}_{slot}", "")
            activity_id = int(raw) if raw.isdigit() and int(raw) in valid_ids else None
            notes = post.get(f"n_{day}_{slot}", "").strip()[:300]
            if activity_id or notes:
                chosen[(day, slot)] = {"activity": activity_id, "notes": notes}
    return chosen


def _chosen_from_trip(trip):
    chosen = {}
    counters = {}
    for item in trip.items.all():
        counters[item.day_number] = counters.get(item.day_number, 0) + 1
        slot = counters[item.day_number]
        if slot <= SLOTS_PER_DAY:
            chosen[(item.day_number, slot)] = {"activity": item.activity_id, "notes": item.notes}
    return chosen


def _chosen_from_suggestion(plan):
    chosen = {}
    for day, activities in plan.items():
        for slot, activity in enumerate(activities, start=1):
            chosen[(day, slot)] = {"activity": activity.id, "notes": ""}
    return chosen


def _grid(days, chosen):
    grid = []
    for day in range(1, days + 1):
        slots = []
        for slot in range(1, SLOTS_PER_DAY + 1):
            info = chosen.get((day, slot), {})
            slots.append({"n": slot, "activity_id": info.get("activity"), "notes": info.get("notes", "")})
        grid.append({"number": day, "slots": slots})
    return grid


# ---------------------------------------------------------------
# Plan a new trip or edit a saved one
# ---------------------------------------------------------------
@login_required
def plan_trip(request, pk):
    destination = get_object_or_404(Destination, pk=pk, is_active=True)
    return _builder(request, destination, trip=None)


@login_required
def trip_edit(request, pk):
    trip = get_object_or_404(Trip, pk=pk, user=request.user)
    return _builder(request, trip.destination, trip=trip)


def _builder(request, destination, trip):
    pref = Preference.objects.filter(user=request.user).first()
    activities = list(destination.activities.filter(is_active=True))
    valid_ids = {a.id for a in activities}
    by_id = {a.id: a for a in activities}

    # Starting values: a saved trip, otherwise the user's preferences
    if trip:
        defaults = {"days": trip.days, "people": trip.people, "start": trip.start_city,
                    "mode": trip.travel_mode,
                    "date": trip.start_date.isoformat() if trip.start_date else ""}
    else:
        defaults = {"days": destination.min_days, "people": 1,
                    "start": pref.start_city if pref else "",
                    "mode": pref.travel_mode if pref else "bus", "date": ""}

    source = request.POST if request.method == "POST" else request.GET
    days = _number(source.get("days"), defaults["days"], 1, 15)
    people = _number(source.get("people"), defaults["people"], 1, 50)
    hours = _number(source.get("hours"), 6, 2, 12)

    start_city = source.get("start", defaults["start"])
    if start_city not in CITIES:
        start_city = ""
    mode = source.get("mode", defaults["mode"])
    if mode not in MODES:
        mode = "bus"
    start_date = _date(source.get("date", defaults["date"]))

    # The stops for each day
    leftover = []
    if request.method == "POST":
        if "suggest" in request.POST:
            plan, leftover = suggest_itinerary(activities, days, hours, SLOTS_PER_DAY)
            chosen = _chosen_from_suggestion(plan)
        else:
            chosen = _read_slots(request.POST, days, valid_ids)
    elif trip:
        chosen = _chosen_from_trip(trip)
    else:
        chosen = {}

    # Cost: the chosen activities replace the destination's average activity cost
    selected = {v["activity"]: by_id[v["activity"]] for v in chosen.values() if v["activity"]}
    activities_cost = sum(float(a.cost) for a in selected.values()) if selected else None
    breakdown = cost_breakdown(destination, days, people, start_city, mode, activities_cost)

    # Save
    if request.method == "POST" and "save" in request.POST:
        with transaction.atomic():
            if trip is None:
                trip = Trip(user=request.user, destination=destination)
            trip.days = days
            trip.people = people
            trip.start_city = start_city
            trip.travel_mode = mode
            trip.start_date = start_date
            trip.total_cost = Decimal(str(round(breakdown["total"], 2)))
            trip.save()

            trip.items.all().delete()
            counters = {}
            items = []
            for (day, slot) in sorted(chosen):
                info = chosen[(day, slot)]
                counters[day] = counters.get(day, 0) + 1
                items.append(ItineraryItem(trip=trip, day_number=day, sequence_no=counters[day],
                                           activity_id=info["activity"], notes=info["notes"]))
            ItineraryItem.objects.bulk_create(items)

        messages.success(request, "Trip saved.")
        return redirect("trip_detail", pk=trip.pk)

    context = {
        "destination": destination,
        "trip": trip,
        "days": days,
        "people": people,
        "hours": hours,
        "start_city": start_city,
        "mode": mode,
        "mode_label": MODES[mode]["label"],
        "start_date": start_date.isoformat() if start_date else "",
        "grid": _grid(days, chosen),
        "activities": activities,
        "selected_count": len(selected),
        "breakdown": breakdown,
        "distance_km": trip_distance_km(destination, start_city),
        "cities": list(CITIES),
        "modes": [(key, info["label"]) for key, info in MODES.items()],
        "leftover": leftover,
    }
    return render(request, "tourism/plan_trip.html", context)


# ---------------------------------------------------------------
# My trips, trip page, delete
# ---------------------------------------------------------------
@login_required
def my_trips(request):
    trips = (Trip.objects.filter(user=request.user)
             .select_related("destination")
             .order_by("-created_at"))
    return render(request, "tourism/my_trips.html", {"trips": trips})


@login_required
def trip_detail(request, pk):
    # user=request.user means nobody can open someone else's trip
    trip = get_object_or_404(Trip.objects.select_related("destination"), pk=pk, user=request.user)
    items = list(trip.items.select_related("activity"))

    days = [{"number": n, "items": [i for i in items if i.day_number == n]}
            for n in range(1, trip.days + 1)]

    used = {i.activity_id: i.activity for i in items if i.activity_id}
    activities_cost = sum(float(a.cost) for a in used.values()) if used else None
    breakdown = cost_breakdown(trip.destination, trip.days, trip.people,
                               trip.start_city, trip.travel_mode, activities_cost)

    return render(request, "tourism/trip_detail.html", {
        "trip": trip,
        "days": days,
        "has_items": bool(items),
        "breakdown": breakdown,
        "mode_label": MODES.get(trip.travel_mode, MODES["bus"])["label"],
        "distance_km": trip_distance_km(trip.destination, trip.start_city),
    })


@login_required
@require_POST
def trip_delete(request, pk):
    trip = get_object_or_404(Trip, pk=pk, user=request.user)
    trip.delete()
    messages.success(request, "Trip deleted.")
    return redirect("my_trips")