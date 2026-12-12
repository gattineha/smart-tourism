from django.contrib.auth import login
from django.db.models import Q
from django.shortcuts import redirect, render
from django.contrib import messages

from .forms import RegistrationForm
from .models import Category, Destination


def destination_list(request):
    destinations = Destination.objects.filter(is_active=True).select_related('category')

    q = request.GET.get('q', '').strip()
    category_id = request.GET.get('category', '')

    if q:
        destinations = destinations.filter(Q(name__icontains=q) | Q(district__icontains=q))
    if category_id.isdigit():
        destinations = destinations.filter(category_id=int(category_id))

    context = {
        'destinations': destinations,
        'categories': Category.objects.all(),
        'q': q,
        'selected_category': category_id,
    }
    return render(request, 'tourism/destination_list.html', context)


def register(request):
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('destination_list')
    else:
        form = RegistrationForm()
    return render(request, 'tourism/register.html', {'form': form})