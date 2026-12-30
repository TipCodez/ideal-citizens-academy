from .models import School


def active_school(request):
    """Use the signed-in user's school for dashboard and navigation branding."""
    if request.user.is_authenticated and request.user.school_id:
        return {"active_school": request.user.school}
    school = School.objects.filter(is_active=True).first()
    return {"active_school": school}
