from rest_framework.routers import DefaultRouter

from .api import MyAppointmentViewSet, MyReportViewSet, PatientViewSet

router = DefaultRouter()
router.register(r"patients", PatientViewSet, basename="api-patient")
router.register(r"my-appointments", MyAppointmentViewSet, basename="api-my-appointment")
router.register(r"my-reports", MyReportViewSet, basename="api-my-report")
urlpatterns = router.urls
