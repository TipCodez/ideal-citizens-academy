from .models import School


def active_school(request):
    """Makes the primary school record (branding) available in every template."""
    school = School.objects.filter(is_active=True).first()
    return {"active_school": school}
