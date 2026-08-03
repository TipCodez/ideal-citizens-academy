from django.contrib import admin

from .models import Assessment, AssessmentScore


class AssessmentScoreInline(admin.TabularInline):
    model = AssessmentScore
    extra = 0


@admin.register(Assessment)
class AssessmentAdmin(admin.ModelAdmin):
    list_display = ("title", "classroom", "subject", "term", "teacher", "status", "assessment_date")
    list_filter = ("school", "term", "kind", "status")
    search_fields = ("title", "classroom__name", "subject__name")
    inlines = [AssessmentScoreInline]


@admin.register(AssessmentScore)
class AssessmentScoreAdmin(admin.ModelAdmin):
    list_display = ("student", "assessment", "score", "is_absent", "entered_by")
    list_filter = ("assessment__school", "is_absent")
    search_fields = ("student__first_name", "student__last_name", "student__admission_number")
