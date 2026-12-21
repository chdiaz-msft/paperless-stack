from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from documents import search, views

urlpatterns = [
    path("login/", LoginView.as_view(template_name="login.html"), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("", search.search, name="search"),
    path("export/", search.export, name="export"),
    path("intake/", views.intake, name="intake"),
    path("intake/status/", views.intake_status, name="intake_status"),
    path("retry/<uuid:pk>/", views.retry, name="retry"),
    path("sources/<uuid:pk>/", views.original, name="original"),
    path("documents/<uuid:pk>/", views.review, name="review"),
    path("documents/<uuid:pk>/regions/", views.review_regions, name="regions"),
]
