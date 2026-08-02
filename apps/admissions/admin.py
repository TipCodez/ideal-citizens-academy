from django.contrib import admin

from .models import AdmissionApplication, AdmissionDecision, AdmissionInterview, AdmissionOffer, ApplicantDocument


class DocumentInline(admin.TabularInline):
    model = ApplicantDocument
    extra = 0


class InterviewInline(admin.TabularInline):
    model = AdmissionInterview
    extra = 0


@admin.register(AdmissionApplication)
class AdmissionApplicationAdmin(admin.ModelAdmin):
    list_display = ("application_number", "full_name", "school", "preferred_class", "fee_status", "status", "created_at")
    list_filter = ("school", "campus", "status", "fee_status", "academic_year")
    search_fields = ("application_number", "first_name", "middle_name", "last_name", "guardian_phone")
    readonly_fields = ("application_number", "submitted_at", "converted_student")
    inlines = [DocumentInline, InterviewInline]


admin.site.register(AdmissionDecision)
admin.site.register(AdmissionOffer)
