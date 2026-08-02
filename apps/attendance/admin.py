from django.contrib import admin

from .models import AttendanceRecord, AttendanceSession


class AttendanceRecordInline(admin.TabularInline):
    model = AttendanceRecord
    extra = 0


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = ("date", "classroom", "term", "status", "marked_count", "absent_count", "submitted_by")
    list_filter = ("school", "campus", "term", "status", "date")
    inlines = [AttendanceRecordInline]


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "session", "status", "arrival_time", "marked_by")
    list_filter = ("status", "session__school", "session__date")
    search_fields = ("student__admission_number", "student__first_name", "student__last_name")
