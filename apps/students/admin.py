from django.contrib import admin

from .models import EmergencyContact, Enrollment, Guardian, Student, StudentGuardian


class GuardianInline(admin.TabularInline):
    model = StudentGuardian
    extra = 0


class EnrollmentInline(admin.TabularInline):
    model = Enrollment
    extra = 0


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("admission_number", "index_number", "full_name", "school", "campus", "status")
    readonly_fields = ("index_number",)
    list_filter = ("school", "campus", "status", "gender")
    search_fields = ("index_number", "admission_number", "first_name", "middle_name", "last_name")
    inlines = [GuardianInline, EnrollmentInline]


@admin.register(Guardian)
class GuardianAdmin(admin.ModelAdmin):
    list_display = ("__str__", "school", "phone", "email")
    list_filter = ("school",)
    search_fields = ("first_name", "last_name", "phone", "email")


admin.site.register(EmergencyContact)
admin.site.register(Enrollment)
admin.site.register(StudentGuardian)
