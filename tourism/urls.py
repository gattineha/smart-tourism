from django.urls import path
from django.contrib.auth import views as auth_views
from . import views, analytics, engagement, advisor, planner, trends

urlpatterns = [
    path('', views.destination_list, name='destination_list'),
    path('destination/<int:pk>/', engagement.destination_detail, name='destination_detail'),
    path('destination/<int:pk>/review/', engagement.review_submit, name='review_submit'),
    path('destination/<int:pk>/review/delete/', engagement.review_delete, name='review_delete'),
    path('compare/', engagement.compare, name='compare'),
    path('recommend/', advisor.recommend, name='recommend'),
    path('preferences/', advisor.preferences, name='preferences'),
    path('plan/<int:pk>/', planner.plan_trip, name='plan_trip'),
    path('trips/', planner.my_trips, name='my_trips'),
    path('trips/<int:pk>/', planner.trip_detail, name='trip_detail'),
    path('trips/<int:pk>/edit/', planner.trip_edit, name='trip_edit'),
    path('trips/<int:pk>/delete/', planner.trip_delete, name='trip_delete'),
    path('dashboard/', analytics.dashboard, name='dashboard'),
    path('trends/', trends.trends, name='trends'),
    path('register/', views.register, name='register'),
    path('login/', auth_views.LoginView.as_view(template_name='tourism/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
]