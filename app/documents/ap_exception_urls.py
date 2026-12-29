from django.urls import path

from . import ap_exceptions

urlpatterns = [
    path("exceptions/", ap_exceptions.exception_list, name="ap_exception_list"),
    path("invoices/<uuid:pk>/exceptions/new/", ap_exceptions.exception_create, name="ap_exception_create"),
    path("exceptions/<uuid:pk>/", ap_exceptions.exception_detail, name="ap_exception_detail"),
]
