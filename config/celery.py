"""The Celery application. Start a worker with `celery -A config worker`."""
import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("nidaan")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "tomorrows-reminders": {
        "task": "patients.tasks.send_tomorrows_reminders",
        "schedule": crontab(hour=7, minute=0),       # 07:00 in CELERY_TIMEZONE
    },
}
