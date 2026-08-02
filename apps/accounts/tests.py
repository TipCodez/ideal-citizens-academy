from django.test import TestCase
from django.urls import reverse

from apps.organisations.models import Campus, School

from .models import User


class TeacherLoginTests(TestCase):
    def setUp(self):
        school = School.objects.create(name="Ideal Citizens Academy", code="ICA")
        campus = Campus.objects.create(school=school, name="Main", code="MAIN")
        self.teacher = User.objects.create_user(
            username="teacher.login",
            email="teacher@example.com",
            password="TeacherPass2026!",
            first_name="Test",
            last_name="Teacher",
            role="teacher",
            school=school,
            campus=campus,
        )

    def test_teacher_can_login_with_username(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "teacher.login", "password": "TeacherPass2026!"},
        )
        self.assertRedirects(response, reverse("dashboard:home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.teacher.pk)

    def test_logged_in_admin_can_switch_to_teacher_from_login_page(self):
        admin = User.objects.create_user(
            username="admin.switch",
            password="AdminPass2026!",
            role="admin",
            school=self.teacher.school,
            campus=self.teacher.campus,
        )
        self.client.force_login(admin)

        login_page = self.client.get(reverse("accounts:login"))
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, "Currently signed in as")

        response = self.client.post(
            reverse("accounts:login"),
            {"username": "teacher.login", "password": "TeacherPass2026!"},
        )

        self.assertRedirects(response, reverse("dashboard:home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.teacher.pk)
        dashboard = self.client.get(reverse("dashboard:home"))
        self.assertContains(dashboard, "Teaching workspace")
        self.assertNotContains(dashboard, "School management")

    def test_teacher_can_login_with_email_case_insensitively(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "TEACHER@EXAMPLE.COM", "password": "TeacherPass2026!"},
        )
        self.assertRedirects(response, reverse("dashboard:home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.teacher.pk)

    def test_username_is_case_insensitive(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "TEACHER.LOGIN", "password": "TeacherPass2026!"},
        )
        self.assertRedirects(response, reverse("dashboard:home"))

    def test_suspended_teacher_cannot_login(self):
        self.teacher.is_suspended = True
        self.teacher.save(update_fields=["is_suspended"])
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "teacher.login", "password": "TeacherPass2026!"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This account is suspended")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_created_user_gets_a_hashed_password_and_can_login(self):
        admin = User.objects.create_user(
            username="creator.admin",
            password="AdminPass2026!",
            role="admin",
            school=self.teacher.school,
            campus=self.teacher.campus,
        )
        self.client.force_login(admin)

        response = self.client.post(
            reverse("accounts:user_create"),
            {
                "username": "created.teacher",
                "first_name": "Created",
                "last_name": "Teacher",
                "email": "created@example.com",
                "phone": "",
                "role": "teacher",
                "school": self.teacher.school_id,
                "campus": self.teacher.campus_id,
                "is_active": "on",
                "password": "CreatedPass2026!",
                "confirm_password": "CreatedPass2026!",
            },
        )

        self.assertRedirects(response, reverse("accounts:user_list"))
        created = User.objects.get(username="created.teacher")
        self.assertTrue(created.has_usable_password())
        self.assertTrue(created.check_password("CreatedPass2026!"))

        self.client.logout()
        login = self.client.post(
            reverse("accounts:login"),
            {"username": "created.teacher", "password": "CreatedPass2026!"},
        )
        self.assertRedirects(login, reverse("dashboard:home"))

    def test_user_creation_rejects_a_missing_or_mismatched_password(self):
        admin = User.objects.create_user(
            username="validation.admin",
            password="AdminPass2026!",
            role="admin",
            school=self.teacher.school,
            campus=self.teacher.campus,
        )
        self.client.force_login(admin)
        base_data = {
            "username": "cannot.login",
            "role": "teacher",
            "school": self.teacher.school_id,
            "campus": self.teacher.campus_id,
            "is_active": "on",
        }

        missing = self.client.post(reverse("accounts:user_create"), base_data)
        self.assertEqual(missing.status_code, 200)
        self.assertFormError(missing.context["form"], "password", "This field is required.")
        self.assertFalse(User.objects.filter(username="cannot.login").exists())

        mismatched = self.client.post(
            reverse("accounts:user_create"),
            {**base_data, "password": "CreatedPass2026!", "confirm_password": "DifferentPass2026!"},
        )
        self.assertEqual(mismatched.status_code, 200)
        self.assertContains(mismatched, "The two passwords do not match.")
        self.assertFalse(User.objects.filter(username="cannot.login").exists())

    def test_existing_user_without_password_can_be_repaired_from_edit(self):
        admin = User.objects.create_user(
            username="repair.admin",
            password="AdminPass2026!",
            role="admin",
            school=self.teacher.school,
            campus=self.teacher.campus,
        )
        broken = User.objects.create_user(
            username="repair.user",
            role="teacher",
            school=self.teacher.school,
            campus=self.teacher.campus,
        )
        self.assertFalse(broken.has_usable_password())
        self.client.force_login(admin)

        response = self.client.post(
            reverse("accounts:user_edit", args=[broken.pk]),
            {
                "username": broken.username,
                "role": broken.role,
                "school": broken.school_id,
                "campus": broken.campus_id,
                "is_active": "on",
                "password": "RepairedPass2026!",
                "confirm_password": "RepairedPass2026!",
            },
        )

        self.assertRedirects(response, reverse("accounts:user_list"))
        broken.refresh_from_db()
        self.assertTrue(broken.check_password("RepairedPass2026!"))
