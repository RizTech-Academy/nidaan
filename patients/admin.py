from django.contrib import admin, messages

from .models import Appointment, Doctor, NotBookedError, Patient, Payment, TestReport


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "city", "created_at")
    list_filter = ("city",)
    search_fields = ("name", "phone")
    autocomplete_fields = ("user",)


@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ("name", "specialisation", "standard_fee")
    search_fields = ("name", "specialisation")


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("patient", "doctor", "scheduled_for", "status", "fee")
    list_filter = ("status", "doctor")
    date_hierarchy = "scheduled_for"
    autocomplete_fields = ("patient",)
    list_select_related = ("patient", "doctor")     # no N+1 in the list view
    # Status and fee change through complete() and cancel(), so a payment is never missed.
    readonly_fields = ("status", "fee")
    actions = ("mark_completed",)

    @admin.action(description="Complete, and record the payment", permissions=["change"])
    def mark_completed(self, request, queryset):
        completed = 0
        for appointment in queryset:
            try:
                appointment.complete()
            except NotBookedError:
                continue
            completed += 1
        self.message_user(request, f"{completed} completed.", messages.SUCCESS)


@admin.register(TestReport)
class TestReportAdmin(admin.ModelAdmin):
    list_display = ("test_name", "patient", "reported_at")
    list_filter = ("test_name",)
    search_fields = ("test_name", "patient__name")
    autocomplete_fields = ("patient",)
    list_select_related = ("patient",)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("appointment", "amount", "paid_at")
    # str(appointment) reads the patient and the doctor, so fetch those too.
    list_select_related = ("appointment__patient", "appointment__doctor")
