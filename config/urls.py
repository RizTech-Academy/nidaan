from django.contrib import admin
from django.urls import include, path

from patients.views import health

urlpatterns = [
    path("healthz/", health, name="health"),
    path("accounts/", include("django.contrib.auth.urls")),      # login, logout, password reset
    path("api/", include("patients.api_urls")),
    path("admin/", admin.site.urls),
    path("", include("patients.urls")),
]
# MEDIA_URL is left out on purpose: scans are medical records, and only
# report_download and the API, which check who is asking, may serve them.
