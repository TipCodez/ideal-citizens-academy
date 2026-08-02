from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.audit.utils import log_action
from apps.accounts.permissions import ADMIN_ROLES, role_required

from .forms import CampusForm, SchoolForm
from .models import Campus, School


@role_required(*ADMIN_ROLES)
def school_list(request):
    schools = School.objects.all().prefetch_related("campuses")
    return render(request, "organisations/school_list.html", {"schools": schools})


@role_required(*ADMIN_ROLES)
def school_create(request):
    if request.method == "POST":
        form = SchoolForm(request.POST, request.FILES)
        if form.is_valid():
            school = form.save()
            log_action(request.user, "create", target=school, description=f"Created school {school.name}.")
            messages.success(request, f"“{school.name}” was created.")
            return redirect("organisations:school_list")
    else:
        form = SchoolForm()
    return render(request, "organisations/school_form.html", {"form": form, "mode": "create"})


@role_required(*ADMIN_ROLES)
def school_edit(request, pk):
    school = get_object_or_404(School, pk=pk)
    if request.method == "POST":
        form = SchoolForm(request.POST, request.FILES, instance=school)
        if form.is_valid():
            school = form.save()
            log_action(request.user, "update", target=school, description=f"Updated school {school.name}.")
            messages.success(request, f"“{school.name}” was updated.")
            return redirect("organisations:school_list")
    else:
        form = SchoolForm(instance=school)
    return render(request, "organisations/school_form.html", {"form": form, "mode": "edit", "school": school})


@role_required(*ADMIN_ROLES)
def campus_list(request):
    campuses = Campus.objects.select_related("school").all()
    return render(request, "organisations/campus_list.html", {"campuses": campuses})


@role_required(*ADMIN_ROLES)
def campus_create(request):
    if request.method == "POST":
        form = CampusForm(request.POST)
        if form.is_valid():
            campus = form.save()
            log_action(request.user, "create", target=campus, description=f"Created campus {campus.name}.")
            messages.success(request, f"“{campus.name}” was created.")
            return redirect("organisations:campus_list")
    else:
        form = CampusForm()
    return render(request, "organisations/campus_form.html", {"form": form, "mode": "create"})


@role_required(*ADMIN_ROLES)
def campus_edit(request, pk):
    campus = get_object_or_404(Campus, pk=pk)
    if request.method == "POST":
        form = CampusForm(request.POST, instance=campus)
        if form.is_valid():
            campus = form.save()
            log_action(request.user, "update", target=campus, description=f"Updated campus {campus.name}.")
            messages.success(request, f"“{campus.name}” was updated.")
            return redirect("organisations:campus_list")
    else:
        form = CampusForm(instance=campus)
    return render(request, "organisations/campus_form.html", {"form": form, "mode": "edit", "campus": campus})
