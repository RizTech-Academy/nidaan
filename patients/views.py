"""The staff pages. LoginRequiredMiddleware asks for a login on every one of them."""
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, permission_required
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import services
from .forms import AppointmentForm, PatientForm, TestReportForm
from .models import Appointment, Doctor, NotBookedError, Patient, TestReport


@login_not_required
def health(request):
    """For the host and the uptime monitor: is the app up, and can it reach the database?"""
    Doctor.objects.exists()
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    """Send each kind of user to the page that is for them."""
    if request.user.has_perm("patients.view_payment"):
        return redirect("dashboard")
    if request.user.has_perm("patients.view_patient"):
        return redirect("patient_list")
    return redirect("api-my-appointment-list")


# --- Patients --------------------------------------------------------------
@permission_required("patients.view_patient", raise_exception=True)
def patient_list(request):
    city = request.GET.get("city", "").strip()              # empty means every city
    search = request.GET.get("q", "").strip()
    patients = Patient.objects.order_by("name", "pk")       # pk settles ties, so pages never overlap
    if city:
        patients = patients.filter(city=city)
    if search:
        patients = patients.filter(Q(name__icontains=search) | Q(phone__icontains=search))
    page = Paginator(patients, 20).get_page(request.GET.get("page"))
    return render(
        request, "patients/patient_list.html", {"patients": page, "city": city, "search": search},
    )


@permission_required("patients.view_patient", raise_exception=True)
def patient_detail(request, patient_id):
    patient = get_object_or_404(Patient, pk=patient_id)
    context = {
        "patient": patient,
        "appointments": patient.appointments.select_related("doctor").order_by("-scheduled_for"),
        "reports": [],
    }
    if request.user.has_perm("patients.view_testreport"):        # a receptionist does not see results
        context["reports"] = patient.reports.order_by("-reported_at")
    return render(request, "patients/patient_detail.html", context)


@permission_required("patients.add_patient", raise_exception=True)
def patient_create(request):
    if request.method == "POST":
        form = PatientForm(request.POST)
        if form.is_valid():
            patient = form.save()
            messages.success(request, f"Added {patient.name}.")
            return redirect("patient_list")
    else:
        form = PatientForm()
    return render(request, "patients/patient_form.html", {"form": form})


# --- Appointments ----------------------------------------------------------
@permission_required("patients.view_appointment", raise_exception=True)
def appointment_list(request):
    appointments = (
        Appointment.objects
        .select_related("patient", "doctor")        # one query, not 1 + 2N
        .order_by("-scheduled_for", "pk")
    )
    page = Paginator(appointments, 20).get_page(request.GET.get("page"))
    return render(request, "patients/appointment_list.html", {"appointments": page})


@permission_required("patients.add_appointment", raise_exception=True)
def appointment_create(request):
    if request.method == "POST":
        form = AppointmentForm(request.POST)
        if form.is_valid():
            try:
                appointment = services.book_appointment(form)
            except IntegrityError:                  # no_double_booking said no
                form.add_error("scheduled_for", "That doctor is already booked at this time.")
            else:
                messages.success(
                    request, f"Booked {appointment.patient} with {appointment.doctor}.",
                )
                return redirect("appointment_list")
    else:
        form = AppointmentForm()
    return render(request, "patients/appointment_form.html", {"form": form})


@permission_required("patients.change_appointment", raise_exception=True)
@require_POST
def appointment_complete(request, pk):
    appointment = get_object_or_404(Appointment, pk=pk)
    try:
        payment = appointment.complete()
    except NotBookedError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Completed. ₹{payment.amount} recorded.")
    return redirect("appointment_list")


@permission_required("patients.change_appointment", raise_exception=True)
@require_POST
def appointment_cancel(request, pk):
    appointment = get_object_or_404(Appointment, pk=pk)
    try:
        appointment.cancel()
    except NotBookedError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Appointment cancelled.")
    return redirect("appointment_list")


# --- Test reports ----------------------------------------------------------
@permission_required("patients.add_testreport", raise_exception=True)
def report_create(request, patient_id):
    patient = get_object_or_404(Patient, pk=patient_id)
    if request.method == "POST":
        form = TestReportForm(request.POST, request.FILES)      # request.FILES for the upload
        if form.is_valid():
            report = form.save(commit=False)
            report.patient = patient
            report.save()
            messages.success(request, "Report recorded.")
            return redirect("patient_detail", patient_id=patient.pk)
    else:
        form = TestReportForm()
    return render(request, "patients/report_form.html", {"form": form, "patient": patient})


def scan_response(report):
    """The scan as a download. The caller has already checked who is asking."""
    if not report.scan:
        raise Http404("This report has no scan.")
    return FileResponse(report.scan.open("rb"), as_attachment=True)


def report_download(request, report_id):
    report = get_object_or_404(TestReport.objects.visible_to(request.user), pk=report_id)
    return scan_response(report)


# --- Dashboard -------------------------------------------------------------
@permission_required("patients.view_payment", raise_exception=True)
def dashboard(request):
    done = Q(appointments__status=Appointment.Status.DONE)
    per_doctor = (
        Doctor.objects
        .annotate(
            appointment_count=Count("appointments"),
            revenue=Sum("appointments__fee", filter=done, default=0),
        )
        .order_by("-revenue", "name")
    )
    totals = Appointment.objects.aggregate(
        booked=Count("id", filter=Q(status=Appointment.Status.BOOKED)),
        done=Count("id", filter=Q(status=Appointment.Status.DONE)),
        revenue=Sum("fee", filter=Q(status=Appointment.Status.DONE), default=0),
    )
    totals["pending_reports"] = TestReport.objects.pending().count()
    return render(request, "patients/dashboard.html", {"per_doctor": per_doctor, "totals": totals})
