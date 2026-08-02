from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ("username", "get_full_name", "role", "school", "campus", "is_active", "is_suspended")
    list_filter = ("role", "school", "campus", "is_active", "is_suspended")
    search_fields = ("username", "first_name", "last_name", "email", "phone")
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("ICA-SMS profile", {"fields": ("role", "school", "campus", "phone", "avatar", "is_suspended", "must_change_password")}),
    )
