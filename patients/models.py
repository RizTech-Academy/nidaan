"""Nidaan domain models: doctors, patients, appointments, test reports and payments.

The data layer for a clinic and diagnostic-lab manager. Field types, relationships,
`on_delete` choices and constraints are all deliberate — see the Django Web Development
course, module "The ORM in Depth" and the capstone.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models, transaction

MAX_SCAN_BYTES = 10 * 1024 * 1024


class NotBookedError(Exception):
    """Raised when an appointment that is already done or cancelled is changed again."""


def validate_scan_size(file):
    if file.size > MAX_SCAN_BYTES:
        raise ValidationError("The scan must be 10 MB or smaller.")


class Doctor(models.Model):
    name = models.CharField(max_length=100)
    specialisation = models.CharField(max_length=100)
    standard_fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("500"))

    def __str__(self):
        return f"Dr {self.name}"


class Patient(models.Model):
    # Linked to a user account so a patient can be given read-only API access to
    # their own records (see the API + access lessons). Optional: staff-created
    # patients may not have a login.
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="patient_profile",
    )
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)          # CharField, not integer: leading zeros, +91
    email = models.EmailField(blank=True)            # for reminders; many patients have none
    city = models.CharField(max_length=60)
    date_of_birth = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["city"])]    # staff filter by city constantly

    def __str__(self):
        return self.name


class AppointmentQuerySet(models.QuerySet):
    def booked(self):
        return self.filter(status=Appointment.Status.BOOKED)

    def for_city(self, city):
        return self.filter(patient__city=city)

    def visible_to(self, user):
        """Staff with the permission see everything; anybody else sees only their own."""
        if not user.is_authenticated:
            return self.none()
        if user.is_staff and user.has_perm("patients.view_appointment"):
            return self
        return self.filter(patient__user=user)


class Appointment(models.Model):
    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="appointments")
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT, related_name="appointments")
    scheduled_for = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.BOOKED)
    fee = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    # When the reminder went out, so that a second run of the job does not send another.
    reminder_sent_at = models.DateTimeField(null=True, blank=True, editable=False)

    objects = AppointmentQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(fee__gte=0), name="fee_non_negative"),
            # A cancelled appointment frees its slot, so it is left out of the rule.
            models.UniqueConstraint(
                fields=["doctor", "scheduled_for"],
                condition=~models.Q(status="cancelled"),
                name="no_double_booking",
            ),
        ]

    def __str__(self):
        return f"{self.patient} with {self.doctor}"

    def _fee_for_patient(self):
        base = self.doctor.standard_fee
        completed = self.patient.appointments.filter(status=self.Status.DONE).count()
        if completed >= 5:                                        # loyalty discount
            return (base * Decimal("0.9")).quantize(Decimal("0.01"))
        return base

    def _lock_booked(self):
        """Lock this row and re-read it. Call inside a transaction."""
        self.refresh_from_db(from_queryset=Appointment.objects.select_for_update())
        if self.status != self.Status.BOOKED:
            raise NotBookedError(f"This appointment is already {self.get_status_display().lower()}.")

    def complete(self):
        """Mark done, set the fee, and record the payment — all together, and only once."""
        with transaction.atomic():
            self._lock_booked()
            self.status = self.Status.DONE
            self.fee = self._fee_for_patient()
            self.save(update_fields=["status", "fee"])
            return Payment.objects.create(appointment=self, amount=self.fee)

    def cancel(self):
        """Cancel a booked appointment, which frees the doctor's slot."""
        with transaction.atomic():
            self._lock_booked()
            self.status = self.Status.CANCELLED
            self.save(update_fields=["status"])


class TestReportQuerySet(models.QuerySet):
    def pending(self):
        """Tests recorded but still waiting for a result."""
        return self.filter(result="")

    def visible_to(self, user):
        """Same rule as appointments, with the permission for reports."""
        if not user.is_authenticated:
            return self.none()
        if user.is_staff and user.has_perm("patients.view_testreport"):
            return self
        return self.filter(patient__user=user)


class TestReport(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="reports")
    # A report outlives the appointment it came from, so SET_NULL, not CASCADE.
    appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name="reports",
    )
    test_name = models.CharField(max_length=120)
    result = models.TextField(blank=True)
    scan = models.FileField(
        upload_to="reports/%Y/%m/", blank=True,
        validators=[FileExtensionValidator(["pdf", "png", "jpg", "jpeg"]), validate_scan_size],
    )
    reported_at = models.DateTimeField(auto_now_add=True)

    objects = TestReportQuerySet.as_manager()

    def __str__(self):
        return f"{self.test_name} for {self.patient}"


class Payment(models.Model):
    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gte=0), name="payment_non_negative"),
        ]

    def __str__(self):
        return f"₹{self.amount} for {self.appointment}"
