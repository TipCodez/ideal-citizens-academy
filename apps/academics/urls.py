from django.urls import path
from apps.dashboard import homework

from . import views

app_name = "academics"

urlpatterns = [
    path("years/", views.year_list, name="year_list"),
    path("years/new/", views.year_create, name="year_create"),
    path("years/<int:pk>/edit/", views.year_edit, name="year_edit"),

    path("terms/", views.term_list, name="term_list"),
    path("terms/new/", views.term_create, name="term_create"),
    path("terms/<int:pk>/edit/", views.term_edit, name="term_edit"),

    path("levels/", views.level_list, name="level_list"),
    path("levels/new/", views.level_create, name="level_create"),
    path("levels/<int:pk>/edit/", views.level_edit, name="level_edit"),

    path("classes/", views.classroom_list, name="classroom_list"),
    path("classes/new/", views.classroom_create, name="classroom_create"),
    path("classes/<int:pk>/edit/", views.classroom_edit, name="classroom_edit"),

    path("subjects/", views.subject_list, name="subject_list"),
    path("subjects/new/", views.subject_create, name="subject_create"),
    path("subjects/<int:pk>/edit/", views.subject_edit, name="subject_edit"),

    path("teacher-assignments/", views.teacher_assignment_list, name="teacher_assignment_list"),
    path("teacher-assignments/new/", views.teacher_assignment_create, name="teacher_assignment_create"),
    path("teacher-assignments/<int:pk>/edit/", views.teacher_assignment_edit, name="teacher_assignment_edit"),

    path("timetable/", views.timetable_list, name="timetable_list"),
    path("timetable/new/", views.timetable_create, name="timetable_create"),
    path("timetable/<int:pk>/edit/", views.timetable_edit, name="timetable_edit"),

    path("homework/", views.homework_list, name="homework_list"),
    path("homework/<int:pk>/submissions/", homework.submissions, name="submissions"),
    path("homework/<int:pk>/submissions/<int:student_id>/", homework.review, name="review"),
    path("homework/new/", views.homework_create, name="homework_create"),
    path("homework/<int:pk>/", views.homework_detail, name="homework_detail"),
    path("homework/<int:pk>/edit/", views.homework_edit, name="homework_edit"),
    path("homework/<int:pk>/publish/", views.homework_publish, name="homework_publish"),
    path("homework/<int:pk>/close/", views.homework_close, name="homework_close"),
]
