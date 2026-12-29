from django.urls import path

from .ap_compare import ap_compare

urlpatterns = [path("invoices/<uuid:pk>/compare/", ap_compare, name="ap_compare")]
