import datetime

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.organisations.models import Campus, School

from .models import (
    AcademicYear,
    ClassRoom,
    EducationLevel,
    HomeworkAssignment,
    Subject,
    TeacherAssignment,
    Term,
    TimetableEntry,
)


class TimetableAndHomeworkTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Ideal Citizens Academy", code="ICA")
        self.other_school = School.objects.create(name="Other School", code="OTH")
        self.campus = Campus.objects.create(school=self.school, name="Main", code="MAIN")
        self.other_campus = Campus.objects.create(school=self.other_school, name="Main", code="MAIN")
        self.level = EducationLevel.objects.create(school=self.school, name="Primary", order=1)
        self.other_level = EducationLevel.objects.create(school=self.other_school, name="Primary", order=1)
        self.year = AcademicYear.objects.create(
            school=self.school,
            name="2026/2027",
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.term = Term.objects.create(
            academic_year=self.year,
            name="Term 1",
            sequence=1,
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2026, 12, 15),
            status="active",
        )
        self.other_year = AcademicYear.objects.create(
            school=self.other_school,
            name="2026/2027",
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.other_term = Term.objects.create(
            academic_year=self.other_year,
            name="Term 1",
            sequence=1,
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2026, 12, 15),
            status="active",
        )
        self.classroom = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 1"
        )
        self.second_classroom = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 2"
        )
        self.other_classroom = ClassRoom.objects.create(
            school=self.other_school, campus=self.other_campus, level=self.other_level, name="Basic 1"
        )
        self.subject = Subject.objects.create(school=self.school, name="Mathematics", code="MATH")
        self.subject.levels.add(self.level)
        self.other_subject = Subject.objects.create(school=self.other_school, name="Mathematics", code="MATH")
        self.teacher = User.objects.create_user(
            username="math-teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.second_teacher = User.objects.create_user(
            username="english-teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.admin = User.objects.create_user(
            username="academic-admin", password="test-password", role="academic_officer", school=self.school, campus=self.campus
        )
        TeacherAssignment.objects.create(
            school=self.school,
            academic_year=self.year,
            classroom=self.classroom,
            subject=self.subject,
            teacher=self.teacher,
        )

    def _entry(self, **overrides):
        values = {
            "school": self.school,
            "campus": self.campus,
            "term": self.term,
            "classroom": self.classroom,
            "subject": self.subject,
            "teacher": self.teacher,
            "weekday": TimetableEntry.Weekday.MONDAY,
            "start_time": datetime.time(8, 0),
            "end_time": datetime.time(9, 0),
        }
        values.update(overrides)
        return TimetableEntry(**values)

    def test_timetable_rejects_overlapping_class_or_teacher(self):
        first = self._entry()
        first.full_clean()
        first.save()

        same_class = self._entry(
            teacher=self.second_teacher,
            start_time=datetime.time(8, 30),
            end_time=datetime.time(9, 30),
        )
        with self.assertRaisesMessage(ValidationError, "overlaps"):
            same_class.full_clean()

        same_teacher = self._entry(
            classroom=self.second_classroom,
            start_time=datetime.time(8, 45),
            end_time=datetime.time(9, 15),
        )
        with self.assertRaisesMessage(ValidationError, "overlaps"):
            same_teacher.full_clean()

        later = self._entry(start_time=datetime.time(9, 0), end_time=datetime.time(10, 0))
        later.full_clean()

    def test_timetable_rejects_cross_tenant_relations(self):
        entry = self._entry(campus=self.other_campus)
        with self.assertRaises(ValidationError):
            entry.full_clean()

    def test_teacher_only_sees_own_timetable(self):
        own = self._entry()
        own.full_clean()
        own.save()
        TimetableEntry.objects.create(
            school=self.school,
            campus=self.campus,
            term=self.term,
            classroom=self.second_classroom,
            subject=self.subject,
            teacher=self.second_teacher,
            weekday=TimetableEntry.Weekday.TUESDAY,
            start_time=datetime.time(10, 0),
            end_time=datetime.time(11, 0),
        )
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("academics:timetable_list"))
        self.assertContains(response, "Monday")
        self.assertContains(response, "08:00")
        self.assertNotContains(response, "10:00")

    def test_homework_requires_assigned_teacher(self):
        homework = HomeworkAssignment(
            school=self.school,
            term=self.term,
            classroom=self.classroom,
            subject=self.subject,
            teacher=self.second_teacher,
            title="Fractions",
            instructions="Complete exercises 1 to 5.",
            assigned_on=datetime.date(2026, 8, 2),
            due_at=timezone.make_aware(datetime.datetime(2026, 8, 5, 17, 0)),
        )
        with self.assertRaisesMessage(ValidationError, "not assigned"):
            homework.full_clean()

    def test_teacher_can_create_publish_and_close_homework(self):
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("academics:homework_create"),
            {
                "school": self.school.pk,
                "term": self.term.pk,
                "classroom": self.classroom.pk,
                "subject": self.subject.pk,
                "teacher": self.teacher.pk,
                "title": "Fractions practice",
                "online_submission": "on",
                "instructions": "Complete exercises 1 to 10 and show your working.",
                "assigned_on": "2026-08-02",
                "due_at": "2026-08-05T17:00",
            },
        )
        self.assertEqual(response.status_code, 302)
        homework = HomeworkAssignment.objects.get()
        self.assertEqual(homework.status, HomeworkAssignment.Status.DRAFT)
        self.assertTrue(homework.online_submission)

        response = self.client.post(reverse("academics:homework_publish", args=[homework.pk]))
        self.assertEqual(response.status_code, 302)
        homework.refresh_from_db()
        self.assertEqual(homework.status, HomeworkAssignment.Status.PUBLISHED)
        self.assertEqual(homework.published_by, self.teacher)
        self.assertIsNotNone(homework.published_at)
        self.assertEqual(self.client.get(reverse("academics:homework_edit", args=[homework.pk])).status_code, 302)

        self.client.post(reverse("academics:homework_close", args=[homework.pk]))
        homework.refresh_from_db()
        self.assertEqual(homework.status, HomeworkAssignment.Status.CLOSED)

    def test_cross_tenant_homework_is_not_visible(self):
        outsider = User.objects.create_user(
            username="other-math", password="test-password", role="teacher", school=self.other_school, campus=self.other_campus
        )
        homework = HomeworkAssignment.objects.create(
            school=self.other_school,
            term=self.other_term,
            classroom=self.other_classroom,
            subject=self.other_subject,
            teacher=outsider,
            title="Hidden homework",
            instructions="Private",
            assigned_on=datetime.date(2026, 8, 2),
            due_at=timezone.make_aware(datetime.datetime(2026, 8, 5, 17, 0)),
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("academics:homework_detail", args=[homework.pk]))
        self.assertEqual(response.status_code, 404)
