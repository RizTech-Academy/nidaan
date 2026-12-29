from django.db.models import ProtectedError
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .models import Appointment, Patient, TestReport
from .permissions import StaffModelPermissions
from .serializers import AppointmentSerializer, PatientSerializer, TestReportSerializer
from .views import scan_response


def exception_handler(exc, context):
    """DRF's handler, plus a clean answer when PROTECT refuses a delete (it would be a 500)."""
    if isinstance(exc, ProtectedError):
        return Response(
            {"detail": "This record has payments or appointments, so it cannot be deleted."},
            status=status.HTTP_409_CONFLICT,
        )
    return drf_exception_handler(exc, context)


class PatientViewSet(viewsets.ModelViewSet):
    """Staff only: every patient, each action needing its model permission."""
    queryset = Patient.objects.order_by("name", "pk")
    serializer_class = PatientSerializer
    permission_classes = [StaffModelPermissions]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "phone"]
    ordering_fields = ["name", "city"]


class MyAppointmentViewSet(viewsets.ReadOnlyModelViewSet):
    """Patient-facing: a logged-in patient sees ONLY their own appointments.

    Object-level access enforced by scoping the queryset to the requesting user —
    forbidden records are never in the result set (see the capstone access lesson).
    """
    serializer_class = AppointmentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return (
            Appointment.objects
            .visible_to(self.request.user)
            .select_related("patient", "doctor")     # no N+1 in the API either
            .order_by("-scheduled_for", "pk")
        )


class MyReportViewSet(viewsets.ReadOnlyModelViewSet):
    """Patient-facing: the patient's own test reports, and the scan of each."""
    serializer_class = TestReportSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return TestReport.objects.visible_to(self.request.user).order_by("-reported_at", "pk")

    @action(detail=True)
    def download(self, request, pk=None):
        return scan_response(self.get_object())      # get_object() looks only in get_queryset()
