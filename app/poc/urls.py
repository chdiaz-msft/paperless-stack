from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path

from documents import llm_views, pilot, search, views

urlpatterns = [
    path("login/", LoginView.as_view(template_name="login.html"), name="login"),
    # Public by design: logging out is POST-only and harmless when already anonymous.
    path("logout/", login_not_required(LogoutView.as_view()), name="logout"),
    path("", search.search, name="search"),
    path("ap/", include("documents.ap_compare_urls")),
    path("ap/", include("documents.ap_repeat_urls")),
    path("ap/", include("documents.ap_exception_urls")),
    path("export/", search.export, name="export"),
    path("intake/", views.intake, name="intake"),
    path("intake/status/", views.intake_status, name="intake_status"),
    path("retry/<uuid:pk>/", views.retry, name="retry"),
    path("documents/<uuid:pk>/retry-model/", llm_views.retry_model, name="retry_model"),
    path("sources/<uuid:pk>/", views.original, name="original"),
    path("documents/<uuid:pk>/", views.review, name="review"),
    path("documents/<uuid:pk>/regions/", views.review_regions, name="regions"),
]

if settings.LAB_STANDALONE:
    urlpatterns.append(path("health/", pilot.health, name="health"))
