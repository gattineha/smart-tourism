import calendar
import math

from django.db.models import Avg, Count, Sum

from .models import Destination, Review

# ---------------------------------------------------------------
# Scoring factors
# ---------------------------------------------------------------
FACTORS = [
    ("interest", "Interest match"),
    ("budget", "Budget fit"),
    ("duration", "Duration fit"),
    ("season", "Season fit"),
    ("rating", "Traveller rating"),
]
DEFAULT_IMPORTANCE = {"interest": 8, "budget": 6, "duration": 3, "season": 3, "rating": 2}
RATING_CONFIDENCE = 5
FALLBACK_MEAN_RATING = 3.5

# ---------------------------------------------------------------
# Travel cost model (estimates, to be checked against real fares)
# ---------------------------------------------------------------
# Starting cities with approximate coordinates (latitude, longitude)
CITIES = {
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
    "Nashik": (19.9975, 73.7898),
    "Nagpur": (21.1458, 79.0882),
    "Chhatrapati Sambhajinagar": (19.8762, 75.3433),
    "Kolhapur": (16.7050, 74.2433),
    "Solapur": (17.6599, 75.9064),
}

# Rupees per km, one way. A car or taxi is shared by up to 4 travellers.
MODES = {
    "bus": {"label": "Bus", "per_km": 2.2, "shared": False},
    "train": {"label": "Train", "per_km": 1.4, "shared": False},
    "car": {"label": "Own car or taxi", "per_km": 6.5, "shared": True},
}

ROAD_FACTOR = 1.3       # road distance is roughly 1.3 times the straight-line distance
MIN_TRANSPORT = 150     # minimum round-trip transport cost per person (Rs)


def haversine_km(lat1, lon1, lat2, lon2):
    """Straight-line distance in km between two points on the Earth (haversine formula)."""
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_phi = p2 - p1
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def trip_distance_km(destination, start_city):
    """Estimated road distance (one way) or None when the starting city or coordinates are unknown."""
    origin = CITIES.get(start_city)
    if not origin or destination.latitude is None or destination.longitude is None:
        return None
    straight = haversine_km(origin[0], origin[1], float(destination.latitude), float(destination.longitude))
    return straight * ROAD_FACTOR


def transport_cost(destination, people=1, start_city="", mode="bus"):
    """Round-trip transport cost per person."""
    km = trip_distance_km(destination, start_city)
    if km is None:
        return float(destination.transport_cost)          # no start city: stored average
    info = MODES.get(mode, MODES["bus"])
    share = max(1, min(people, 4)) if info["shared"] else 1
    return max(MIN_TRANSPORT, round(km * 2 * info["per_km"] / share))


def cost_breakdown(destination, days, people, start_city="", mode="bus", activities_cost=None):
    """
    Splits the estimated cost into parts. Costs are per person; total is for the group.
    activities_cost: sum of the chosen activities, or None to use the destination's average.
    """
    transport = float(transport_cost(destination, people, start_city, mode))
    stay = float(destination.stay_cost_per_day) * days
    food = float(destination.food_cost_per_day) * days
    activities = float(destination.activity_cost) if activities_cost is None else float(activities_cost)
    per_person = transport + stay + food + activities
    return {
        "transport": transport,
        "stay": stay,
        "food": food,
        "activities": activities,
        "per_person": per_person,
        "total": per_person * people,
    }


# ---------------------------------------------------------------
# Itinerary generator
# ---------------------------------------------------------------
def suggest_itinerary(activities, days, hours_per_day=6, max_per_day=4):
    """
    Greedy balanced packing: take the longest activities first and put each one on the
    least-loaded day that still has room (hours and number of stops).
    Returns (plan, leftover): plan = {day: [activity, ...]}, leftover = activities that did not fit.
    """
    plan = {day: [] for day in range(1, days + 1)}
    used = {day: 0.0 for day in plan}
    leftover = []

    for activity in sorted(activities, key=lambda a: (-float(a.duration_hours), a.name)):
        hours = float(activity.duration_hours)
        candidates = [day for day in plan
                      if len(plan[day]) < max_per_day and used[day] + hours <= hours_per_day]
        if not candidates:
            leftover.append(activity)
            continue
        day = min(candidates, key=lambda d: (used[d], d))
        plan[day].append(activity)
        used[day] += hours

    return plan, leftover


# ---------------------------------------------------------------
# Weights
# ---------------------------------------------------------------
def normalize_weights(importance=None):
    """Turns importance values (0-10) into weights that add up to exactly 1."""
    importance = importance or {}
    raw = {}
    for key, _label in FACTORS:
        try:
            value = float(importance.get(key, DEFAULT_IMPORTANCE[key]))
        except (TypeError, ValueError):
            value = float(DEFAULT_IMPORTANCE[key])
        raw[key] = max(0.0, value)

    total = sum(raw.values())
    if total == 0:
        raw = {key: float(v) for key, v in DEFAULT_IMPORTANCE.items()}
        total = sum(raw.values())
    return {key: value / total for key, value in raw.items()}


# ---------------------------------------------------------------
# Ratings (Bayesian average)
# ---------------------------------------------------------------
def rating_stats():
    """Returns (overall average rating, {destination_id: (review count, sum of ratings)})."""
    overall = Review.objects.aggregate(avg=Avg("rating"))["avg"]
    mean = float(overall) if overall else FALLBACK_MEAN_RATING
    per_place = {
        row["destination_id"]: (row["n"], row["total"])
        for row in Review.objects.values("destination_id").annotate(n=Count("id"), total=Sum("rating"))
    }
    return mean, per_place


def bayesian_rating(count, total, mean, confidence=RATING_CONFIDENCE):
    """A weighted average that trusts places with few reviews less."""
    return (confidence * mean + total) / (confidence + count)


# ---------------------------------------------------------------
# Recommendation
# ---------------------------------------------------------------
def recommend_destinations(budget, days, month, interest_ids, people=1, limit=5,
                           importance=None, start_city="", mode="bus"):
    """
    budget       : budget per person in rupees
    days         : number of days the user has
    month        : travel month (1-12)
    interest_ids : list of Category ids the user likes
    importance   : dict like {"interest": 8, "budget": 6, ...} (0-10), optional
    start_city   : one of CITIES, or "" to use each destination's average transport cost
    mode         : "bus", "train" or "car"
    Returns a ranked list of dictionaries, best first.
    """
    if budget <= 0:
        return []

    weights = normalize_weights(importance)
    interest_ids = set(interest_ids)
    month_name = calendar.month_name[month]
    mean_rating, rating_data = rating_stats()
    results = []

    destinations = Destination.objects.filter(is_active=True).select_related("category")

    for d in destinations:
        # ---------- STEP 1: hard rules ----------
        if days < d.min_days:
            continue
        if interest_ids and d.category_id not in interest_ids:
            continue

        trip_days = min(days, d.max_days)
        cost = cost_breakdown(d, trip_days, people, start_city, mode)["per_person"]
        if cost > budget:
            continue

        reasons = []
        scores = {}

        # ---------- STEP 2: score each factor out of 100 ----------
        if not interest_ids:
            scores["interest"] = 50
        else:
            scores["interest"] = 100
            reasons.append(f"Matches your interest in {d.category.name}")

        scores["budget"] = 100 - (cost / budget) * 50
        reasons.append(f"Estimated Rs {cost:,.0f} per person, Rs {budget - cost:,.0f} within your budget")

        km = trip_distance_km(d, start_city)
        if km is not None:
            reasons.append(f"About {km:,.0f} km from {start_city} by road")

        if d.min_days <= days <= d.max_days:
            scores["duration"] = 100
            reasons.append(f"Your {days} day(s) fit the ideal {d.min_days}-{d.max_days} days")
        else:
            scores["duration"] = max(0, 100 - 25 * (days - d.max_days))
            reasons.append(f"Best enjoyed in {d.min_days}-{d.max_days} days (planned for {trip_days})")

        if month in d.best_months_list():
            scores["season"] = 100
            reasons.append(f"{month_name} is a good time to visit")
        else:
            scores["season"] = 40
            reasons.append(f"{month_name} is not the ideal season")

        count, total = rating_data.get(d.pk, (0, 0))
        fair = bayesian_rating(count, total, mean_rating)
        scores["rating"] = (fair - 1) / 4 * 100
        if weights["rating"] > 0:
            if count:
                reasons.append(f"Rated {total / count:.1f} out of 5 by {count} traveller{'s' if count != 1 else ''}")
            else:
                reasons.append("No reviews yet, so an average rating is assumed")

        # ---------- STEP 3: weighted total, with a breakdown ----------
        parts = []
        total_score = 0.0
        for key, label in FACTORS:
            points = weights[key] * scores[key]
            total_score += points
            parts.append({
                "key": key,
                "label": label,
                "score": round(scores[key]),
                "weight": round(weights[key] * 100),
                "points": round(points, 1),
            })

        results.append({
            "destination": d,
            "score": round(total_score, 1),
            "parts": parts,
            "trip_days": trip_days,
            "cost_per_person": cost,
            "cost_total": cost * people,
            "distance_km": km,
            "reasons": reasons,
            "rating_count": count,
        })

    # ---------- STEP 4: rank ----------
    results.sort(key=lambda r: (-r["score"], r["cost_per_person"]))
    return results[:limit]