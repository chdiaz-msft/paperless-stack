from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from documents import search, views

urlpatterns = [
    path("login/", LoginView.as_view(template_name="login.html"), name="login"),
    # Public by design: logging out is POST-only and harmless when already anonymous.
    path("logout/", login_not_required(LogoutView.as_view()), name="logout"),
    path("", search.search, name="search"),
    path("export/", search.export, name="export"),
    path("intake/", views.intake, name="intake"),
    path("intake/status/", views.intake_status, name="intake_status"),
    path("intake/stickers.pdf", views.sticker_sheet, name="sticker_sheet"),
    path("retry/<uuid:pk>/", views.retry, name="retry"),
    path("sources/<uuid:pk>/", views.original, name="original"),
    path("documents/<uuid:pk>/", views.review, name="review"),
    path("documents/<uuid:pk>/regions/", views.review_regions, name="regions"),
]
