import calendar
import math

MIN_MONTHS = 24    # at least two years of consecutive monthly data
HOLDOUT = 6        # the last 6 months are hidden from each method to test it
HORIZON = 3        # months to forecast
MA_WINDOW = 3      # months used by the moving average

assert MIN_MONTHS - HOLDOUT >= 12, "the training part must cover a full year"


def month_index(year, month):
    """One number per month, so consecutive months differ by exactly 1."""
    return year * 12 + (month - 1)


def month_from_index(index):
    return index // 12, index % 12 + 1


# ---------------------------------------------------------------
# Forecasting methods. Each takes the known values (oldest first)
# and returns n_ahead predictions for the months that follow.
# ---------------------------------------------------------------
def moving_average(values, n_ahead):
    """Average of the last 3 months, repeated."""
    level = sum(values[-MA_WINDOW:]) / MA_WINDOW
    return [level] * n_ahead


def seasonal_naive(values, n_ahead):
    """Same month last year."""
    series = list(values)
    predicted = []
    for _ in range(n_ahead):
        value = series[-12]
        predicted.append(value)
        series.append(value)
    return predicted


def seasonal_mean(values, n_ahead):
    """Average of the same calendar month in all past years."""
    n = len(values)
    predicted = []
    for step in range(n_ahead):
        same_month = values[(n + step) % 12:n:12]
        predicted.append(sum(same_month) / len(same_month))
    return predicted


METHODS = {
    "moving_average": ("3-month moving average", moving_average),
    "seasonal_naive": ("Same month last year", seasonal_naive),
    "seasonal_mean": ("Average of the same month in all past years", seasonal_mean),
}


# ---------------------------------------------------------------
# Testing the methods on data they have not seen
# ---------------------------------------------------------------
def evaluate(values):
    """
    Hides the last HOLDOUT months, lets each method predict them from the earlier data,
    and measures the error. Returns the methods ordered from most to least accurate.
    MAE  = average size of the error
    RMSE = like MAE but punishes big misses more
    MAPE = average error as a percentage of the real value
    """
    train, test = values[:-HOLDOUT], values[-HOLDOUT:]
    scored = []
    for key, (label, method) in METHODS.items():
        predicted = method(train, HOLDOUT)
        errors = [p - a for p, a in zip(predicted, test)]
        mae = sum(abs(e) for e in errors) / len(errors)
        rmse = math.sqrt(sum(e * e for e in errors) / len(errors))
        percent = [abs(e) / a * 100 for e, a in zip(errors, test) if a]
        mape = sum(percent) / len(percent) if percent else None
        scored.append((mae, rmse, key, label, mape))

    scored.sort(key=lambda row: (row[0], row[1]))
    return [
        {"key": key, "label": label, "mae": round(mae), "rmse": round(rmse),
         "mape": None if mape is None else round(mape, 1)}
        for mae, rmse, key, label, mape in scored
    ]


# ---------------------------------------------------------------
# Forecast for one destination
# ---------------------------------------------------------------
def forecast_destination(destination):
    """
    Returns a dictionary whose "status" is:
      "insufficient" : fewer than MIN_MONTHS records, so no forecast is made
      "gaps"         : enough records but some months are missing in between
      "ok"           : forecast, history and accuracy scores are included
    """
    records = list(destination.popularity.order_by("year", "month"))
    count = len(records)
    if count < MIN_MONTHS:
        return {"status": "insufficient", "have": count, "need": MIN_MONTHS}

    indexes = [month_index(r.year, r.month) for r in records]
    if indexes != list(range(indexes[0], indexes[0] + count)):
        return {"status": "gaps", "have": count, "need": MIN_MONTHS}

    values = [r.visitors for r in records]
    scores = evaluate(values)
    best = scores[0]
    predicted = METHODS[best["key"]][1](values, HORIZON)

    forecast = []
    for step, value in enumerate(predicted, start=1):
        year, month = month_from_index(indexes[-1] + step)
        forecast.append({"year": year, "month": month,
                         "label": f"{calendar.month_abbr[month]} {year}",
                         "visitors": round(value)})

    history = [{"label": f"{calendar.month_abbr[r.month]} {r.year}", "visitors": r.visitors}
               for r in records]

    return {
        "status": "ok",
        "have": count,
        "history": history,
        "scores": scores,
        "best": best,
        "forecast": forecast,
        "simulated": any(r.is_simulated for r in records),
        "sources": sorted({r.source for r in records}),
    }


def seasonal_profile(records):
    """Average visitors for each calendar month (January to December)."""
    buckets = {month: [] for month in range(1, 13)}
    for record in records:
        buckets[record.month].append(record.visitors)
    return [round(sum(buckets[m]) / len(buckets[m])) if buckets[m] else 0 for m in range(1, 13)]