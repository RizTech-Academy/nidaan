"""Create the clinic's roles, or bring them back to this list. Safe to run on every deploy.

    python manage.py setup_roles
"""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

ROLES = {
    "Receptionists": [
        "view_patient", "add_patient", "change_patient",
        "view_appointment", "add_appointment", "change_appointment",
        "view_doctor",
    ],
    "Technicians": [
        "view_patient", "view_testreport", "add_testreport", "change_testreport",
    ],
    "Managers": [
        "view_patient", "add_patient", "change_patient",
        "view_appointment", "add_appointment", "change_appointment",
        "view_doctor", "add_doctor", "change_doctor",
        "view_testreport", "view_payment",
    ],
}


class Command(BaseCommand):
    help = "Create or update the Receptionists, Technicians and Managers groups."

    def handle(self, *args, **options):
        for name, codenames in ROLES.items():
            group, _ = Group.objects.get_or_create(name=name)
            permissions = Permission.objects.filter(
                content_type__app_label="patients", codename__in=codenames,
            )
            group.permissions.set(permissions)
            self.stdout.write(f"{name}: {permissions.count()} permissions")
