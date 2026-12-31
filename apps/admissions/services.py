from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.students.models import Enrollment, Guardian, Student, StudentGuardian
from apps.accounts.provisioning import provision_family
from apps.notifications.services import notify_family

from .models import AdmissionApplication, AdmissionOffer


def _next_admission_number(application):
    base = f"{application.school.code}/{application.academic_year.start_date.year}/{application.pk:04d}"
    candidate = base
    suffix = 1
    while Student.objects.filter(school=application.school, admission_number=candidate).exists():
        suffix += 1
        candidate = f"{base}-{suffix}"
    return candidate


def matching_guardians(application):
    return Guardian.objects.filter(
        school_id=application.school_id, phone=application.guardian_phone,
        first_name__iexact=application.guardian_first_name, last_name__iexact=application.guardian_last_name,
    )


@transaction.atomic
def convert_application(application, actor, verified_guardian_id=None):
    application = AdmissionApplication.objects.select_for_update(of=("self",)).select_related(
        "school", "campus", "academic_year", "preferred_class"
    ).get(pk=application.pk)
    if application.converted_student_id:
        return application.converted_student, False
    if application.status != AdmissionApplication.Status.APPROVED:
        raise ValidationError("Only approved applications can be converted.")
    try:
        offer = application.offer
    except AdmissionOffer.DoesNotExist:
        raise ValidationError("An admission offer must exist before conversion.")
    if not offer.accepted_at:
        raise ValidationError("The admission offer must be accepted before conversion.")

    student = Student(
        school=application.school,
        campus=application.campus,
        admission_number=_next_admission_number(application),
        first_name=application.first_name,
        middle_name=application.middle_name,
        last_name=application.last_name,
        date_of_birth=application.date_of_birth,
        gender=application.gender,
        admission_date=timezone.localdate(),
        previous_school=application.previous_school,
        address=application.home_address,
        medical_notes=application.medical_notes,
        status=Student.Status.ACTIVE,
        created_by=actor,
    )
    student.full_clean()
    student.save()

    matches = matching_guardians(application).select_for_update()
    guardian = None
    if verified_guardian_id:
        guardian = matches.filter(pk=verified_guardian_id).first()
        if not guardian:
            raise ValidationError("The guardian record changed. Check the guardian details again.")
    elif matches.exists():
        if application.guardian_email and matches.count() == 1:
            guardian = matches.filter(email__iexact=application.guardian_email).first()
        if not guardian:
            raise ValidationError("Confirm the matching guardian before creating the student record.")
    if not guardian:
        guardian = Guardian.objects.create(
            school=application.school,
            first_name=application.guardian_first_name,
            last_name=application.guardian_last_name,
            phone=application.guardian_phone,
            email=application.guardian_email,
            address=application.guardian_address,
            created_by=actor,
        )
    StudentGuardian.objects.create(
        student=student,
        guardian=guardian,
        relationship=application.guardian_relationship,
        is_primary=True,
        can_pick_up=True,
        receives_academic_updates=True,
        receives_financial_updates=True,
        created_by=actor,
    )
    enrollment = Enrollment(
        student=student,
        academic_year=application.academic_year,
        classroom=application.preferred_class,
        enrolled_on=timezone.localdate(),
        status=Enrollment.Status.ACTIVE,
        created_by=actor,
    )
    enrollment.full_clean()
    enrollment.save()
    provision_family(student, actor)
    application.converted_student = student
    application.status = AdmissionApplication.Status.CONVERTED
    application.save(update_fields=["converted_student", "status", "updated_at"])
    notify_family("admission", student, student.pk)
    return student, True
