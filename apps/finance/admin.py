from django.contrib import admin

from .models import Expense, ExpenseCategory, FeeStructure, Invoice, InvoiceLine, Payment


@admin.register(FeeStructure)
class FeeStructureAdmin(admin.ModelAdmin):
    list_display = ("name", "term", "classroom", "amount", "due_date", "is_active")
    list_filter = ("school", "term", "category", "is_active")


class InvoiceLineInline(admin.TabularInline):
    model = InvoiceLine
    extra = 0
    readonly_fields = ("fee_structure", "description", "amount")


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    readonly_fields = ("receipt_number", "amount", "method", "paid_on", "reference", "received_by")


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "student", "term", "due_date", "status")
    list_filter = ("school", "term", "status")
    search_fields = ("invoice_number", "student__first_name", "student__last_name", "student__admission_number")
    inlines = [InvoiceLineInline, PaymentInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("receipt_number", "invoice", "amount", "method", "paid_on", "received_by")
    list_filter = ("school", "method", "paid_on")
    search_fields = ("receipt_number", "reference", "invoice__invoice_number", "invoice__student__last_name")
    readonly_fields = (
        "school", "invoice", "receipt_number", "amount", "balance_after", "method", "paid_on",
        "reference", "note", "received_by", "created_by", "created_at", "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "school", "is_active")
    list_filter = ("school", "is_active")
    search_fields = ("name", "description")


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("expense_number", "vendor", "category", "amount", "expense_date", "status")
    list_filter = ("school", "status", "category", "expense_date")
    search_fields = ("expense_number", "vendor", "description", "payment_reference")
    readonly_fields = (
        "school", "expense_number", "category", "vendor", "description", "amount", "expense_date", "status",
        "review_note", "payment_method", "payment_reference", "paid_on", "payment_note", "submitted_by",
        "submitted_at", "reviewed_by", "reviewed_at", "paid_by", "paid_at", "created_by", "created_at", "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
