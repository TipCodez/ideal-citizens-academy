from django.contrib import admin

from .models import AcademicYear, ClassRoom, EducationLevel, GradeBoundary, GradeScale, HomeworkAssignment, Subject, TeacherAssignment, Term, TimetableEntry


class TermInline(admin.TabularInline):
    model = Term
    extra = 0


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = ("name", "school", "start_date", "end_date", "status", "term_count")
    list_filter = ("school", "status")
    inlines = [TermInline]


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ("name", "academic_year", "sequence", "start_date", "end_date", "status")
    list_filter = ("academic_year", "status")


@admin.register(EducationLevel)
class EducationLevelAdmin(admin.ModelAdmin):
    list_display = ("name", "school", "order")
    list_filter = ("school",)


@admin.register(ClassRoom)
class ClassRoomAdmin(admin.ModelAdmin):
    list_display = ("name", "level", "campus", "class_teacher", "capacity", "is_active")
    list_filter = ("school", "campus", "level", "is_active")
    search_fields = ("name", "stream")


class GradeBoundaryInline(admin.TabularInline):
    model = GradeBoundary
    extra = 0


@admin.register(GradeScale)
class GradeScaleAdmin(admin.ModelAdmin):
    list_display = ("name", "school", "is_default")
    inlines = [GradeBoundaryInline]


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "school", "is_core", "is_active")
    list_filter = ("school", "is_core", "is_active")
    search_fields = ("name", "code")


@admin.register(TeacherAssignment)
class TeacherAssignmentAdmin(admin.ModelAdmin):
    list_display = ("teacher", "subject", "classroom", "academic_year", "is_primary", "is_active")
    list_filter = ("school", "academic_year", "classroom", "subject", "is_active")


@admin.register(TimetableEntry)
class TimetableEntryAdmin(admin.ModelAdmin):
    list_display = ("get_weekday_display", "start_time", "end_time", "classroom", "subject", "teacher", "term", "is_active")
    list_filter = ("school", "campus", "term", "weekday", "classroom", "is_active")


@admin.register(HomeworkAssignment)
class HomeworkAssignmentAdmin(admin.ModelAdmin):
    list_display = ("title", "classroom", "subject", "teacher", "assigned_on", "due_at", "status")
    list_filter = ("school", "term", "classroom", "subject", "status")
    search_fields = ("title", "instructions")
