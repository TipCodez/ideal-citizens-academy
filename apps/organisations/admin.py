from django.contrib import admin

from .models import Campus, School


class CampusInline(admin.TabularInline):
    model = Campus
    extra = 0


@admin.register(School)
class SchoolAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "phone", "email", "is_active", "campus_count")
    search_fields = ("name", "code")
    inlines = [CampusInline]


@admin.register(Campus)
class CampusAdmin(admin.ModelAdmin):
    list_display = ("name", "school", "code", "is_main", "is_active")
    list_filter = ("school", "is_main", "is_active")
    search_fields = ("name", "code")
