import calendar

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .forms import PreferenceForm
from .models import Preference
from .services import DEFAULT_IMPORTANCE, FACTORS, recommend_destinations


@login_required
def recommend(request):
    results = None
    searched = False
    extra = {}

    if request.method == "POST":
        form = PreferenceForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            importance = {key: data[f"w_{key}"] for key, _label in FACTORS}

            # Remember the sliders for the rest of this login session
            request.session["importance"] = importance

            pref, _ = Preference.objects.update_or_create(
                user=request.user,
                defaults={
                    "budget": data["budget"],
                    "days": data["days"],
                    "travel_month": data["travel_month"],
                },
            )
            pref.interests.set(data["interests"])

            results = recommend_destinations(
                budget=data["budget"],
                days=data["days"],
                month=data["travel_month"],
                interest_ids=[c.id for c in data["interests"]],
                people=data["people"],
                importance=importance,
            )
            searched = True
            extra = {
                "people": data["people"],
                "month_name": calendar.month_name[data["travel_month"]],
            }
    else:
        initial = {}
        saved = Preference.objects.filter(user=request.user).first()
        if saved:
            initial = {
                "budget": saved.budget,
                "days": saved.days,
                "travel_month": saved.travel_month,
                "interests": saved.interests.all(),
            }
        importance = request.session.get("importance", DEFAULT_IMPORTANCE)
        for key, _label in FACTORS:
            initial[f"w_{key}"] = importance.get(key, DEFAULT_IMPORTANCE[key])
        form = PreferenceForm(initial=initial)

    context = {"form": form, "results": results, "searched": searched, "factors": FACTORS}
    context.update(extra)
    return render(request, "tourism/recommend.html", context)