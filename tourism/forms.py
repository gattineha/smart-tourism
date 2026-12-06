import calendar

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Category, Preference
from .services import CITIES, DEFAULT_IMPORTANCE, FACTORS, MODES

MONTH_CHOICES = [(i, calendar.month_name[i]) for i in range(1, 13)]
CITY_CHOICES = [("", "Not sure (use the average cost)")] + [(name, name) for name in CITIES]
MODE_CHOICES = [(key, info["label"]) for key, info in MODES.items()]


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


class RegistrationForm(UserCreationForm):
    """Registration with the full name and a unique email address (as in the ERD)."""

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "first_name", "email")
        labels = {"first_name": "Full name", "email": "Email address"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["email"].required = True

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class PreferenceForm(forms.Form):
    """The form on the recommendation page."""
    budget = forms.IntegerField(min_value=500, label="Budget per person (Rs)")
    days = forms.IntegerField(min_value=1, max_value=15, label="Number of days")
    people = forms.IntegerField(min_value=1, max_value=50, initial=1, label="Number of travellers")
    travel_month = forms.TypedChoiceField(choices=MONTH_CHOICES, coerce=int, label="Travel month")
    start_city = forms.ChoiceField(choices=CITY_CHOICES, required=False, label="Starting city")
    travel_mode = forms.ChoiceField(choices=MODE_CHOICES, required=False, initial="bus", label="Travel mode")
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
        for name in ("travel_month", "start_city", "travel_mode"):
            self.fields[name].widget.attrs["class"] = "form-select"

    def weight_fields(self):
        """The five sliders, ready for the template to loop over."""
        return [
            {"key": key, "label": label, "field": self[f"w_{key}"]}
            for key, label in FACTORS
        ]


class PreferenceModelForm(forms.ModelForm):
    """The Preferences page: saved settings for the logged-in user."""
    travel_month = forms.TypedChoiceField(choices=MONTH_CHOICES, coerce=int, label="Usual travel month")
    start_city = forms.ChoiceField(choices=CITY_CHOICES, required=False, label="Starting city")
    travel_mode = forms.ChoiceField(choices=MODE_CHOICES, label="Usual travel mode")
    interests = forms.ModelMultipleChoiceField(
        queryset=Category.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Interests",
    )

    class Meta:
        model = Preference
        fields = ["budget", "days", "travel_month", "start_city", "travel_mode", "interests"]
        labels = {"budget": "Budget per person (Rs)", "days": "Number of days"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("budget", "days"):
            self.fields[name].widget.attrs["class"] = "form-control"
        for name in ("travel_month", "start_city", "travel_mode"):
            self.fields[name].widget.attrs["class"] = "form-select"

    def clean_budget(self):
        value = self.cleaned_data["budget"]
        if value < 500:
            raise forms.ValidationError("Budget must be at least Rs 500.")
        return value

    def clean_days(self):
        value = self.cleaned_data["days"]
        if not 1 <= value <= 15:
            raise forms.ValidationError("Days must be between 1 and 15.")
        return value