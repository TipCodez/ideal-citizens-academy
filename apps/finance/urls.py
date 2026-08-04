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
    path("expense-categories/", views.expense_category_list, name="expense_category_list"),
    path("expense-categories/new/", views.expense_category_create, name="expense_category_create"),
    path("expense-categories/<int:pk>/edit/", views.expense_category_edit, name="expense_category_edit"),
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/new/", views.expense_create, name="expense_create"),
    path("expenses/<int:pk>/", views.expense_detail, name="expense_detail"),
    path("expenses/<int:pk>/edit/", views.expense_edit, name="expense_edit"),
    path("expenses/<int:pk>/submit/", views.expense_submit, name="expense_submit"),
    path("expenses/<int:pk>/review/", views.expense_review, name="expense_review"),
    path("expenses/<int:pk>/pay/", views.expense_mark_paid, name="expense_mark_paid"),
    path("summary/", views.finance_summary, name="finance_summary"),
]
