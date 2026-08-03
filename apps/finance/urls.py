from django.urls import path

from . import views


app_name = "finance"

urlpatterns = [
    path("fees/", views.fee_list, name="fee_list"),
    path("fees/new/", views.fee_create, name="fee_create"),
    path("fees/<int:pk>/edit/", views.fee_edit, name="fee_edit"),
    path("invoices/", views.invoice_list, name="invoice_list"),
    path("invoices/generate/", views.invoice_generate, name="invoice_generate"),
    path("invoices/<int:pk>/", views.invoice_detail, name="invoice_detail"),
    path("invoices/<int:pk>/void/", views.invoice_void, name="invoice_void"),
    path("invoices/<int:invoice_pk>/payments/new/", views.payment_create, name="payment_create"),
    path("receipts/<int:pk>/", views.receipt_detail, name="receipt_detail"),
]
