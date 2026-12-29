"""Tests for Nidaan — weighted towards the risky paths: money, invariants and access.

Run with:  python manage.py test
Set DATABASE_URL to a PostgreSQL database to include the test with two threads.
"""
import logging
import tempfile
import threading
from datetime import datetime, timedelta
from decimal import Decimal
from unittest import mock

import factory
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from config.celery import app as celery_app

from .models import Appointment, Doctor, NotBookedError, Patient, Payment, TestReport
from .tasks import send_appointment_reminder, send_tomorrows_reminders

User = get_user_model()


def setUpModule():
    logging.disable(logging.WARNING)             # the tests cause 403s and 404s on purpose
    celery_app.conf.task_always_eager = True     # .delay() runs the task here: no broker needed


def tearDownModule():
    logging.disable(logging.NOTSET)


# --- factories -------------------------------------------------------------
class DoctorFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Doctor

    name = factory.Sequence(lambda n: f"Doc{n}")
    specialisation = "General"


class PatientFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Patient

    name = factory.Sequence(lambda n: f"Patient {n}")
    phone = factory.Sequence(lambda n: f"09810000{n:03d}")
    email = factory.Sequence(lambda n: f"patient{n}@example.com")
    city = "Pune"


class AppointmentFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Appointment

    patient = factory.SubFactory(PatientFactory)
    doctor = factory.SubFactory(DoctorFactory)
    # An hour apart, so two of them never want the same slot by accident
    scheduled_for = factory.Sequence(lambda n: timezone.now() + timedelta(hours=n))


def staff_user(role):
    """A staff member in one of the clinic's roles."""
    call_command("setup_roles", stdout=mock.Mock())
    user = User.objects.create_user(role.lower(), password="pw-123456", is_staff=True)
    user.groups.add(Group.objects.get(name=role))
    return user


# --- money and invariants --------------------------------------------------
class AppointmentModelTests(TestCase):
    def test_booked_returns_only_booked_appointments(self):
        doctor = DoctorFactory()
        AppointmentFactory.create_batch(3, doctor=doctor)
        AppointmentFactory(status=Appointment.Status.DONE)
        self.assertEqual(Appointment.objects.booked().count(), 3)

    def test_complete_sets_status_fee_and_payment(self):
        appt = AppointmentFactory(doctor=DoctorFactory(standard_fee=Decimal("800")))
        appt.complete()
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.DONE)
        self.assertEqual(appt.fee, Decimal("800"))
        self.assertEqual(Payment.objects.get(appointment=appt).amount, Decimal("800"))

    def test_sixth_visit_gets_the_loyalty_discount(self):
        patient = PatientFactory()
        AppointmentFactory.create_batch(5, patient=patient, status=Appointment.Status.DONE)
        appt = AppointmentFactory(patient=patient, doctor=DoctorFactory(standard_fee=Decimal("555.55")))
        self.assertEqual(appt.complete().amount, Decimal("500.00"))

    def test_completing_twice_records_one_payment(self):
        appt = AppointmentFactory()
        stale_copy = Appointment.objects.get(pk=appt.pk)         # still says "booked"
        appt.complete()
        with self.assertRaises(NotBookedError):
            stale_copy.complete()
        self.assertEqual(Payment.objects.filter(appointment=appt).count(), 1)

    def test_status_rolls_back_when_the_payment_fails(self):
        appt = AppointmentFactory()
        with mock.patch.object(Payment.objects, "create", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                appt.complete()
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.BOOKED)

    def test_negative_fee_is_rejected(self):
        with self.assertRaises(IntegrityError):
            AppointmentFactory(fee=Decimal("-1"))

    def test_double_booking_is_rejected(self):
        slot = timezone.now()
        doctor = DoctorFactory()
        AppointmentFactory(doctor=doctor, scheduled_for=slot)
        with self.assertRaises(IntegrityError):
            AppointmentFactory(doctor=doctor, scheduled_for=slot)

    def test_cancelling_frees_the_slot(self):
        slot = timezone.now()
        doctor = DoctorFactory()
        AppointmentFactory(doctor=doctor, scheduled_for=slot).cancel()
        AppointmentFactory(doctor=doctor, scheduled_for=slot)
        self.assertEqual(Appointment.objects.booked().count(), 1)


class CompleteRaceTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")                # SQLite has no row locks
    def test_two_requests_at_once_record_one_payment(self):
        appt = AppointmentFactory()
        together = threading.Barrier(2)
        results = []

        def request():
            try:
                copy = Appointment.objects.get(pk=appt.pk)       # both read "booked"
                together.wait(timeout=5)
                copy.complete()
                results.append("completed")
            except NotBookedError:
                results.append("refused")
            finally:
                connection.close()

        threads = [threading.Thread(target=request) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["completed", "refused"])
        self.assertEqual(Payment.objects.filter(appointment=appt).count(), 1)


# --- the staff pages -------------------------------------------------------
class StaffPageTests(TestCase):
    def test_every_page_asks_for_a_login(self):
        patient = PatientFactory()
        pages = [
            reverse("home"), reverse("dashboard"), reverse("patient_list"), reverse("patient_create"),
            reverse("patient_detail", args=[patient.pk]), reverse("report_create", args=[patient.pk]),
            reverse("appointment_list"), reverse("appointment_create"),
            reverse("report_download", args=[1]),
        ]
        for page in pages:
            with self.subTest(page=page):
                self.assertRedirects(self.client.get(page), f"/accounts/login/?next={page}",
                                     fetch_redirect_response=False)

    def test_a_patient_login_cannot_open_staff_pages(self):
        self.client.force_login(PatientFactory(user=User.objects.create_user("asha")).user)
        for name in ["dashboard", "patient_list", "patient_create", "appointment_list"]:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_each_role_opens_its_own_pages(self):
        self.client.force_login(staff_user("Receptionists"))
        self.assertEqual(self.client.get(reverse("appointment_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 403)
        self.client.force_login(staff_user("Managers"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_patient_list_searches_and_filters(self):
        self.client.force_login(staff_user("Receptionists"))
        PatientFactory(name="Asha", city="Pune")
        PatientFactory(name="Bhavna", city="Mumbai")
        self.assertContains(self.client.get("/patients/"), "Bhavna")
        response = self.client.get("/patients/", {"city": "Pune", "q": "ash"})
        self.assertContains(response, "Asha")
        self.assertNotContains(response, "Bhavna")

    def test_booking_redirects_and_sends_one_confirmation(self):
        self.client.force_login(staff_user("Receptionists"))
        patient, doctor = PatientFactory(), DoctorFactory()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("appointment_create"), {
                "patient": patient.pk, "doctor": doctor.pk, "scheduled_for": "2099-01-05T10:30",
            })
        self.assertRedirects(response, reverse("appointment_list"))
        self.assertEqual([message.to for message in mail.outbox], [[patient.email]])
        self.assertIn("05 Jan 2099 at 10:30 AM", mail.outbox[0].body)     # clinic time, not UTC

    def test_booking_a_taken_slot_shows_an_error(self):
        self.client.force_login(staff_user("Receptionists"))
        slot = timezone.make_aware(datetime(2099, 1, 5, 10, 30))
        taken = AppointmentFactory(scheduled_for=slot)
        response = self.client.post(reverse("appointment_create"), {
            "patient": taken.patient.pk, "doctor": taken.doctor.pk, "scheduled_for": "2099-01-05T10:30",
        })
        self.assertContains(response, "already booked at this time")
        self.assertEqual(Appointment.objects.count(), 1)

    def test_completing_needs_a_post(self):
        self.client.force_login(staff_user("Receptionists"))
        appt = AppointmentFactory()
        url = reverse("appointment_complete", args=[appt.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.client.post(url)                                    # the second click changes nothing
        self.assertEqual(Payment.objects.filter(appointment=appt).count(), 1)

    def test_appointment_list_does_not_grow_queries_with_rows(self):
        self.client.force_login(staff_user("Receptionists"))
        AppointmentFactory()
        with self.assertNumQueries(6):       # session, user, 2 for permissions, count, page
            self.client.get(reverse("appointment_list"))
        AppointmentFactory.create_batch(10)
        with self.assertNumQueries(6):
            self.client.get(reverse("appointment_list"))

    def test_dashboard_counts_only_completed_work_as_revenue(self):
        self.client.force_login(staff_user("Managers"))
        doctor = DoctorFactory(standard_fee=Decimal("800"))
        AppointmentFactory(doctor=doctor).complete()
        AppointmentFactory(doctor=doctor, fee=Decimal("999"))    # booked, not earned yet
        TestReport.objects.create(patient=PatientFactory(), test_name="CBC")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["totals"],
                         {"booked": 1, "done": 1, "revenue": Decimal("800"), "pending_reports": 1})
        self.assertEqual(response.context["per_doctor"][0].revenue, Decimal("800"))


# --- medical files ---------------------------------------------------------
class ReportFileTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()                   # never write into the real media/
        self.addCleanup(folder.cleanup)
        settings = override_settings(MEDIA_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def upload(self, name, content=b"%PDF-1.7 scan"):
        self.patient = PatientFactory(user=User.objects.create_user("asha"))
        self.client.force_login(staff_user("Technicians"))
        return self.client.post(
            reverse("report_create", args=[self.patient.pk]),
            {"test_name": "X-ray", "scan": SimpleUploadedFile(name, content)},
        )

    def test_only_the_owner_and_permitted_staff_can_download(self):
        self.assertRedirects(self.upload("scan.pdf"), reverse("patient_detail", args=[self.patient.pk]))
        report = TestReport.objects.get()
        url = reverse("report_download", args=[report.pk])
        self.assertEqual(self.client.get(url).getvalue(), b"%PDF-1.7 scan")          # the technician
        self.client.force_login(self.patient.user)
        self.assertEqual(self.client.get(url).getvalue(), b"%PDF-1.7 scan")          # the owner
        self.client.force_login(User.objects.create_user("someone-else"))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(staff_user("Receptionists"))     # staff, without the permission
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(f"/media/{report.scan.name}").status_code, 404)

    def test_other_file_types_are_refused(self):
        self.assertContains(self.upload("scan.html"), "not allowed")
        self.assertFalse(TestReport.objects.exists())

    def test_a_page_renamed_to_pdf_is_refused(self):
        response = self.upload("scan.pdf", b"<script>alert(1)</script>")
        self.assertContains(response, "does not match its name")
        self.assertFalse(TestReport.objects.exists())


# --- the API ---------------------------------------------------------------
class PatientAPIAccessTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user("asha", password="pw-123456")
        self.patient = PatientFactory(user=self.user)
        self.mine = AppointmentFactory(patient=self.patient)
        self.theirs = AppointmentFactory()

    def test_anonymous_requests_are_refused(self):
        for path in ["patients", "my-appointments", "my-reports"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f"/api/{path}/").status_code, 403)

    def test_patient_sees_only_own_appointments(self):
        self.client.force_authenticate(self.user)
        response = self.client.get("/api/my-appointments/")
        self.assertEqual([row["id"] for row in response.json()["results"]], [self.mine.pk])
        url = f"/api/my-appointments/{self.theirs.pk}/"
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_patient_sees_only_own_reports(self):
        mine = TestReport.objects.create(patient=self.patient, test_name="CBC")
        theirs = TestReport.objects.create(patient=self.theirs.patient, test_name="HIV")
        self.client.force_authenticate(self.user)
        response = self.client.get("/api/my-reports/")
        self.assertEqual([row["id"] for row in response.json()["results"]], [mine.pk])
        for path in [f"{theirs.pk}/", f"{theirs.pk}/download/"]:
            self.assertEqual(self.client.get(f"/api/my-reports/{path}").status_code, 404)

    def test_patient_cannot_read_or_change_the_patient_register(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/patients/").status_code, 403)
        url = f"/api/patients/{self.theirs.patient.pk}/"
        self.assertEqual(self.client.patch(url, {"name": "Changed"}).status_code, 403)

    def test_staff_need_the_permission_for_each_action(self):
        self.client.force_authenticate(staff_user("Technicians"))        # may view, may not add
        self.assertEqual(self.client.get("/api/patients/").status_code, 200)
        data = {"name": "Chetan", "phone": "09812345000", "city": "Nagpur"}
        self.assertEqual(self.client.post("/api/patients/", data).status_code, 403)
        self.client.force_authenticate(staff_user("Receptionists"))
        self.assertEqual(self.client.post("/api/patients/", data).status_code, 201)

    def test_a_patient_with_a_payment_cannot_be_deleted(self):
        self.mine.complete()
        self.client.force_authenticate(User.objects.create_superuser("boss"))
        response = self.client.delete(f"/api/patients/{self.patient.pk}/")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Patient.objects.filter(pk=self.patient.pk).exists())

    def test_anonymous_user_sees_nothing_through_the_manager(self):
        self.assertFalse(Appointment.objects.visible_to(AnonymousUser()).exists())


# --- background work -------------------------------------------------------
class ReminderTests(TestCase):
    def setUp(self):
        self.tomorrow = timezone.localtime() + timedelta(days=1)

    def test_tomorrows_booked_appointments_get_one_reminder(self):
        due = AppointmentFactory(scheduled_for=self.tomorrow)
        AppointmentFactory(scheduled_for=self.tomorrow + timedelta(days=1))           # too early
        AppointmentFactory(scheduled_for=self.tomorrow, status=Appointment.Status.CANCELLED)
        AppointmentFactory(scheduled_for=self.tomorrow, patient=PatientFactory(email=""))
        self.assertEqual(send_tomorrows_reminders(), 1)
        self.assertEqual(send_tomorrows_reminders(), 0)           # the job runs again
        self.assertEqual([message.to for message in mail.outbox], [[due.patient.email]])

    def test_a_reminder_queued_twice_is_sent_once(self):
        appt = AppointmentFactory(scheduled_for=self.tomorrow)
        send_appointment_reminder(appt.pk)
        send_appointment_reminder(appt.pk)
        self.assertEqual(len(mail.outbox), 1)

    def test_an_appointment_cancelled_after_queuing_gets_no_reminder(self):
        appt = AppointmentFactory(scheduled_for=self.tomorrow)
        appt.cancel()
        send_appointment_reminder(appt.pk)
        self.assertEqual(mail.outbox, [])


class OperationsTests(TestCase):
    def test_health_page(self):
        self.assertEqual(self.client.get("/healthz/").content, b"ok")

    def test_seed_refuses_to_run_in_production(self):
        patient = PatientFactory()
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            call_command("seed")
        self.assertTrue(Patient.objects.filter(pk=patient.pk).exists())
