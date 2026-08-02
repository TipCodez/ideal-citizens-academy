import datetime
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, Subject, Term
from apps.organisations.models import Campus, School

User = get_user_model()


class Command(BaseCommand):
    help = "Seeds ICA-SMS with demo data for Ideal Citizens Academy (Phase 1)."

    def handle(self, *args, **options):
        school, created = School.objects.get_or_create(
            code="ICA",
            defaults=dict(
                name="Ideal Citizens Academy",
                motto="Building the Future Today",
                address="Accra, Ghana",
                phone="+233 20 000 0000",
                email="info@idealcitizensacademy.edu.gh",
                established_year=2012,
                primary_color="#092A48",
                accent_color="#16C8D0",
            ),
        )
        logo_path = Path("/home/claude/ica_sms/static/img/logo.jpg")
        if created and logo_path.exists() and not school.logo:
            with open(logo_path, "rb") as f:
                school.logo.save("logo.jpg", File(f), save=True)
        self.stdout.write(self.style.SUCCESS(f"School: {school.name} ({'created' if created else 'exists'})"))

        main_campus, _ = Campus.objects.get_or_create(
            school=school, code="MAIN",
            defaults=dict(name="Main Campus", address="Accra, Ghana", is_main=True),
        )

        levels_data = [("Nursery", 1), ("Kindergarten", 2), ("Primary", 3), ("Junior High School", 4)]
        levels = {}
        for name, order in levels_data:
            level, _ = EducationLevel.objects.get_or_create(school=school, name=name, defaults={"order": order})
            levels[name] = level

        year, _ = AcademicYear.objects.get_or_create(
            school=school, name="2026/2027",
            defaults=dict(start_date=datetime.date(2026, 9, 1), end_date=datetime.date(2027, 7, 31), status="active"),
        )
        term_data = [
            ("Term 1", 1, datetime.date(2026, 9, 1), datetime.date(2026, 12, 12), "active"),
            ("Term 2", 2, datetime.date(2027, 1, 11), datetime.date(2027, 4, 2), "upcoming"),
            ("Term 3", 3, datetime.date(2027, 4, 26), datetime.date(2027, 7, 31), "upcoming"),
        ]
        for name, seq, start, end, status in term_data:
            Term.objects.get_or_create(
                academic_year=year, sequence=seq,
                defaults=dict(name=name, start_date=start, end_date=end, status=status),
            )

        subjects_data = [
            ("Mathematics", "MATH", True), ("English Language", "ENG", True),
            ("Integrated Science", "SCI", True), ("Social Studies", "SOC", True),
            ("Religious & Moral Education", "RME", False), ("Creative Arts", "ART", False),
            ("French", "FRE", False), ("Computing / ICT", "ICT", True),
        ]
        for name, code, is_core in subjects_data:
            subject, _ = Subject.objects.get_or_create(school=school, code=code, defaults={"name": name, "is_core": is_core})
            subject.levels.add(levels["Primary"], levels["Junior High School"])

        classes_data = [
            ("Nursery 1", "Nursery"), ("Nursery 2", "Nursery"),
            ("KG 1", "Kindergarten"), ("KG 2", "Kindergarten"),
            ("Basic 1", "Primary"), ("Basic 2", "Primary"), ("Basic 3", "Primary"),
            ("Basic 4", "Primary"), ("Basic 5", "Primary"), ("Basic 6", "Primary"),
            ("JHS 1", "Junior High School"), ("JHS 2", "Junior High School"), ("JHS 3", "Junior High School"),
        ]
        for name, level_name in classes_data:
            ClassRoom.objects.get_or_create(
                school=school, campus=main_campus, name=name,
                defaults=dict(level=levels[level_name], capacity=35),
            )

        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser(
                username="admin", email="admin@idealcitizensacademy.edu.gh",
                password="ICA-Admin2026!", first_name="School", last_name="Administrator",
                role="admin", school=school, campus=main_campus,
            )
            self.stdout.write(self.style.SUCCESS("Superuser 'admin' created (password: ICA-Admin2026!)"))

        demo_users = [
            ("h.mensah", "Helena", "Mensah", "headteacher"),
            ("k.owusu", "Kwame", "Owusu", "teacher"),
            ("a.boateng", "Ama", "Boateng", "accountant"),
            ("j.parent", "Joseph", "Adjei", "parent"),
        ]
        for username, first, last, role in demo_users:
            user, made = User.objects.get_or_create(
                username=username,
                defaults=dict(first_name=first, last_name=last, role=role, school=school, campus=main_campus),
            )
            if made:
                user.set_password("ICA-Demo2026!")
                user.save()

        self.stdout.write(self.style.SUCCESS("Seed complete."))
