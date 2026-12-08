import calendar

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count
from django.shortcuts import render

from .forecasting import HORIZON, MIN_MONTHS, forecast_destination, seasonal_profile
from .models import Destination


@staff_member_required
def trends(request):
    destinations = list(
        Destination.objects.filter(is_active=True)
        .annotate(months=Count("popularity"))
        .order_by("-months", "name")
    )

    selected = None
    raw = request.GET.get("d", "")
    if raw.isdigit():
        selected = next((d for d in destinations if d.pk == int(raw)), None)
    if selected is None and destinations:
        selected = destinations[0]

    result = None
    trend_chart = None
    season_chart = None

    if selected:
        result = forecast_destination(selected)

        records = list(selected.popularity.order_by("year", "month"))
        if records:
            season_chart = {
                "labels": [calendar.month_abbr[m] for m in range(1, 13)],
                "values": seasonal_profile(records),
            }

        if result["status"] == "ok":
            history = result["history"]
            forecast = result["forecast"]
            trend_chart = {
                "labels": [h["label"] for h in history] + [f["label"] for f in forecast],
                # the recorded line stops where the forecast begins
                "history": [h["visitors"] for h in history] + [None] * len(forecast),
                # the forecast line starts at the last real value so the two lines join
                "forecast": [None] * (len(history) - 1) + [history[-1]["visitors"]]
                            + [f["visitors"] for f in forecast],
            }

    return render(request, "tourism/trends.html", {
        "destinations": destinations,
        "selected": selected,
        "result": result,
        "chart_data": {"trend": trend_chart, "season": season_chart},
        "min_months": MIN_MONTHS,
        "horizon": HORIZON,
    })