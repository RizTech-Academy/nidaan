"""Seed sample data so the app is populated to explore. Development only.

    python manage.py seed
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patients.models import Appointment, Doctor, Patient, Payment


class Command(BaseCommand):
    help = "DELETE all clinic data, then create sample doctors, patients and appointments."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed deletes every record, so it runs only when DJANGO_DEBUG=True.")

        Payment.objects.all().delete()              # first: a payment protects its appointment
        Appointment.objects.all().delete()
        Patient.objects.all().delete()
        Doctor.objects.all().delete()

        rao = Doctor.objects.create(name="Rao", specialisation="Cardiology",
                                    standard_fee=Decimal("800"))
        iyer = Doctor.objects.create(name="Iyer", specialisation="Pathology",
                                     standard_fee=Decimal("500"))

        cities = ["Pune", "Mumbai", "Pune", "Nagpur", "Pune", "Mumbai"]
        now = timezone.now()
        for i, city in enumerate(cities):
            patient = Patient.objects.create(
                name=f"Patient {i}", phone=f"09810000{i:03d}", city=city,
                email=f"patient{i}@example.com",
            )
            appointment = Appointment.objects.create(
                patient=patient,
                doctor=rao if i % 2 == 0 else iyer,
                scheduled_for=now + timedelta(days=i, hours=i),
                fee=Decimal("500") + i * 100,
                status=Appointment.Status.BOOKED if i % 2 == 0 else Appointment.Status.DONE,
            )
            if appointment.status == Appointment.Status.DONE:
                Payment.objects.create(appointment=appointment, amount=appointment.fee)

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {Doctor.objects.count()} doctors, "
            f"{Patient.objects.count()} patients, "
            f"{Appointment.objects.count()} appointments."
        ))
