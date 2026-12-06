import calendar

from django import forms

from .models import Category
from .services import FACTORS, DEFAULT_IMPORTANCE

MONTH_CHOICES = [(i, calendar.month_name[i]) for i in range(1, 13)]


class RangeInput(forms.NumberInput):
    """A slider instead of a number box."""
    input_type = "range"


def _slider(label, key):
    return forms.IntegerField(
        min_value=0,
        max_value=10,
        initial=DEFAULT_IMPORTANCE[key],
        label=label,
        widget=RangeInput(attrs={"min": 0, "max": 10, "step": 1, "class": "form-range"}),
    )


class PreferenceForm(forms.Form):
    budget = forms.IntegerField(min_value=500, label="Budget per person (Rs)")
    days = forms.IntegerField(min_value=1, max_value=15, label="Number of days")
    people = forms.IntegerField(min_value=1, max_value=50, initial=1, label="Number of travellers")
    travel_month = forms.TypedChoiceField(choices=MONTH_CHOICES, coerce=int, label="Travel month")
    interests = forms.ModelMultipleChoiceField(
        queryset=Category.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Interests",
    )

    # How much each factor matters (0 = ignore, 10 = very important)
    w_interest = _slider("Interest match", "interest")
    w_budget = _slider("Budget fit", "budget")
    w_duration = _slider("Duration fit", "duration")
    w_season = _slider("Season fit", "season")
    w_rating = _slider("Traveller rating", "rating")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("budget", "days", "people"):
            self.fields[name].widget.attrs["class"] = "form-control"
        self.fields["travel_month"].widget.attrs["class"] = "form-select"

    def weight_fields(self):
        """The five sliders, ready for the template to loop over."""
        return [
            {"key": key, "label": label, "field": self[f"w_{key}"]}
            for key, label in FACTORS
        ]