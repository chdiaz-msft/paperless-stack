from django.urls import path

from . import ap_repeat

urlpatterns = [
    path("repeats/", ap_repeat.shortlist, name="ap_repeat_list"),
    path("repeats/<uuid:pk>/", ap_repeat.review, name="ap_repeat"),
]
