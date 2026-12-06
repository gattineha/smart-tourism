import calendar

from django.db.models import Avg, Count, Sum

from .models import Destination, Review

# The five factors used to score a destination
FACTORS = [
    ("interest", "Interest match"),
    ("budget", "Budget fit"),
    ("duration", "Duration fit"),
    ("season", "Season fit"),
    ("rating", "Traveller rating"),
]

# How important each factor is on a 0-10 scale (where the sliders start)
DEFAULT_IMPORTANCE = {"interest": 8, "budget": 6, "duration": 3, "season": 3, "rating": 2}

# Bayesian rating: every place starts with this many "virtual" average reviews
RATING_CONFIDENCE = 5
FALLBACK_MEAN_RATING = 3.5   # used only when there are no reviews at all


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
        raw[key] = max(0.0, value)          # negative values count as 0

    total = sum(raw.values())
    if total == 0:                          # all sliders at 0: fall back to defaults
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
def recommend_destinations(budget, days, month, interest_ids, people=1, limit=5, importance=None):
    """
    budget       : budget per person in rupees
    days         : number of days the user has
    month        : travel month (1-12)
    interest_ids : list of Category ids the user likes
    importance   : dict like {"interest": 8, "budget": 6, ...} (0-10), optional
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
        # ---------- STEP 1: hard rules (remove unsuitable places) ----------
        if days < d.min_days:
            continue                                  # too few days
        if interest_ids and d.category_id not in interest_ids:
            continue                                  # not an interest the user chose

        trip_days = min(days, d.max_days)
        cost = float(d.estimated_cost(trip_days))
        if cost > budget:
            continue                                  # too expensive

        reasons = []
        scores = {}                                   # each factor scored 0-100

        # ---------- STEP 2: score each factor out of 100 ----------
        # Interest
        if not interest_ids:
            scores["interest"] = 50                   # nothing chosen: neutral
        else:
            scores["interest"] = 100
            reasons.append(f"Matches your interest in {d.category.name}")

        # Budget: 100 when free, 50 when it uses the whole budget
        scores["budget"] = 100 - (cost / budget) * 50
        reasons.append(f"Estimated Rs {cost:,.0f} per person, Rs {budget - cost:,.0f} within your budget")

        # Duration
        if d.min_days <= days <= d.max_days:
            scores["duration"] = 100
            reasons.append(f"Your {days} day(s) fit the ideal {d.min_days}-{d.max_days} days")
        else:
            scores["duration"] = max(0, 100 - 25 * (days - d.max_days))
            reasons.append(f"Best enjoyed in {d.min_days}-{d.max_days} days (planned for {trip_days})")

        # Season
        if month in d.best_months_list():
            scores["season"] = 100
            reasons.append(f"{month_name} is a good time to visit")
        else:
            scores["season"] = 40
            reasons.append(f"{month_name} is not the ideal season")

        # Traveller rating (Bayesian average turned into 0-100)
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
            "reasons": reasons,
            "rating_count": count,
        })

    # ---------- STEP 4: rank (highest score first, cheaper wins a tie) ----------
    results.sort(key=lambda r: (-r["score"], r["cost_per_person"]))
    return results[:limit]


# ---------------------------------------------------------------
# Budget breakdown (unchanged)
# ---------------------------------------------------------------
def cost_breakdown(destination, days, people):
    """Splits the estimated cost into parts. Costs are per person; total is for the group."""
    transport = float(destination.transport_cost)
    stay = float(destination.stay_cost_per_day) * days
    food = float(destination.food_cost_per_day) * days
    activities = float(destination.activity_cost)
    per_person = transport + stay + food + activities
    return {
        "transport": transport,
        "stay": stay,
        "food": food,
        "activities": activities,
        "per_person": per_person,
        "total": per_person * people,
    }