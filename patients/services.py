"""Operations that reach outside our own models (see the service-layer lesson)."""
from django.db import transaction

from .tasks import send_booking_confirmation


def book_appointment(form):
    """Save a valid AppointmentForm, and send a confirmation once the row is committed.

    robust=True: if the queue is down the error is logged, and the booking still stands.
    """
    with transaction.atomic():
        appointment = form.save()
        transaction.on_commit(
            lambda: send_booking_confirmation.delay(appointment.pk), robust=True,
        )
    return appointment
