from django import forms
from django.utils import timezone

from .models import Appointment, Patient, TestReport


class PatientForm(forms.ModelForm):
    class Meta:
        model = Patient
        fields = ["name", "phone", "email", "city", "date_of_birth"]
        widgets = {"date_of_birth": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_phone(self):
        phone = self.cleaned_data["phone"]
        digits = phone.lstrip("+").replace(" ", "")
        if not digits.isdigit() or len(digits) < 10:
            raise forms.ValidationError("Enter a valid phone number (at least 10 digits).")
        return phone


class AppointmentForm(forms.ModelForm):
    class Meta:
        model = Appointment
        fields = ["patient", "doctor", "scheduled_for"]     # explicit fields, never "__all__"
        widgets = {
            "scheduled_for": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M",
            ),
        }

    def clean_scheduled_for(self):
        scheduled_for = self.cleaned_data["scheduled_for"]
        if scheduled_for < timezone.now():
            raise forms.ValidationError("Choose a time in the future.")
        return scheduled_for


# How each allowed file type begins. The name of a file proves nothing about its content.
SCAN_SIGNATURES = {
    "pdf": b"%PDF-",
    "png": b"\x89PNG\r\n\x1a\n",
    "jpg": b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
}


class TestReportForm(forms.ModelForm):
    class Meta:
        model = TestReport
        fields = ["test_name", "result", "scan"]

    def clean_scan(self):
        scan = self.cleaned_data["scan"]
        if scan:                                            # the model has checked the extension
            signature = SCAN_SIGNATURES.get(scan.name.rsplit(".", 1)[-1].lower(), b"")
            scan.seek(0)
            if not scan.read(len(signature)) == signature:
                raise forms.ValidationError("The content of this file does not match its name.")
            scan.seek(0)
        return scan
