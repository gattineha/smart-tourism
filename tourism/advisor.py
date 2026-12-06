import calendar

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import PreferenceForm, PreferenceModelForm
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
            start_city = data.get("start_city") or ""
            mode = data.get("travel_mode") or "bus"

            # Remember the sliders for the rest of this login session
            request.session["importance"] = importance

            pref, _ = Preference.objects.update_or_create(
                user=request.user,
                defaults={
                    "budget": data["budget"],
                    "days": data["days"],
                    "travel_month": data["travel_month"],
                    "start_city": start_city,
                    "travel_mode": mode,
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
                start_city=start_city,
                mode=mode,
            )
            searched = True
            extra = {
                "people": data["people"],
                "month_name": calendar.month_name[data["travel_month"]],
                "start_city": start_city,
                "mode": mode,
            }
    else:
        initial = {}
        saved = Preference.objects.filter(user=request.user).first()
        if saved:
            initial = {
                "budget": saved.budget,
                "days": saved.days,
                "travel_month": saved.travel_month,
                "start_city": saved.start_city,
                "travel_mode": saved.travel_mode,
                "interests": saved.interests.all(),
            }
        importance = request.session.get("importance", DEFAULT_IMPORTANCE)
        for key, _label in FACTORS:
            initial[f"w_{key}"] = importance.get(key, DEFAULT_IMPORTANCE[key])
        form = PreferenceForm(initial=initial)

    context = {"form": form, "results": results, "searched": searched, "factors": FACTORS}
    context.update(extra)
    return render(request, "tourism/recommend.html", context)


@login_required
def preferences(request):
    saved = Preference.objects.filter(user=request.user).first()
    form = PreferenceModelForm(request.POST or None, instance=saved)

    if request.method == "POST" and form.is_valid():
        pref = form.save(commit=False)
        pref.user = request.user
        pref.save()
        form.save_m2m()
        messages.success(request, "Your preferences were saved.")
        return redirect("preferences")

    return render(request, "tourism/preferences.html", {"form": form})