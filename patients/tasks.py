"""Background work. Run by a Celery worker, never inside a request."""
from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.core.mail import send_mail
from django.utils import timezone

from .models import Appointment


def _when(appointment):
    return timezone.localtime(appointment.scheduled_for).strftime("%d %b %Y at %I:%M %p")


@shared_task(autoretry_for=(SMTPException, OSError), retry_backoff=True, max_retries=5)
def send_booking_confirmation(appointment_id):               # pass the id, not the object
    appointment = Appointment.objects.select_related("patient", "doctor").get(pk=appointment_id)
    if not appointment.patient.email:
        return
    send_mail(
        "Your appointment is booked",
        f"Dear {appointment.patient.name}, you are booked with {appointment.doctor} "
        f"on {_when(appointment)}.",
        None,                                                # None means DEFAULT_FROM_EMAIL
        [appointment.patient.email],
    )


@shared_task(autoretry_for=(SMTPException, OSError), retry_backoff=True, max_retries=5)
def send_appointment_reminder(appointment_id):
    appointment = Appointment.objects.select_related("patient", "doctor").get(pk=appointment_id)
    # Read the state again: it may have been cancelled, or reminded, since it was queued.
    if (
        appointment.status != Appointment.Status.BOOKED
        or appointment.reminder_sent_at
        or not appointment.patient.email
    ):
        return
    send_mail(
        "Reminder: your appointment",
        f"Dear {appointment.patient.name}, this is a reminder of your appointment with "
        f"{appointment.doctor} on {_when(appointment)}.",
        None,
        [appointment.patient.email],
    )
    appointment.reminder_sent_at = timezone.now()
    appointment.save(update_fields=["reminder_sent_at"])


@shared_task
def send_tomorrows_reminders():
    """Run every morning by Celery Beat: queue one small task for each appointment."""
    tomorrow = timezone.localdate() + timedelta(days=1)
    ids = list(
        Appointment.objects.booked()
        .filter(scheduled_for__date=tomorrow, reminder_sent_at__isnull=True)
        .exclude(patient__email="")
        .values_list("pk", flat=True)
    )
    for appointment_id in ids:
        send_appointment_reminder.delay(appointment_id)
    return len(ids)
