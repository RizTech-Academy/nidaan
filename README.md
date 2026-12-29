# Nidaan — a clinic & diagnostic-lab manager

Nidaan (निदान, *diagnosis*) is the reference application for RizTech Academy's
[**Django Web Development**](https://www.riztechacademy.com/learn/django-web-development)
course. It is the software a small clinic or diagnostic lab runs its day on —
patients, doctors, appointments, test reports and billing — built to the standard the
course teaches: an honest data model, efficient queries, proper access control for
sensitive data, concurrency-safe money handling, tests, and a real deployment.

This repository is here so a learner who gets stuck has correct, runnable code to
compare against. Read it alongside the lessons; type the code yourself rather than
cloning it.

## What it does

- **Patients, doctors, appointments, test reports, payments** — a connected relational
  model with deliberate field types, `on_delete` choices and database constraints
  (a fee is never negative; a doctor can't be double-booked, and a cancelled
  appointment frees its slot).
- **The Django admin** as a real operational tool for clinic staff.
- **Staff pages** — patients, booking, completing and cancelling, test reports with an
  uploaded scan, and a dashboard. Every page needs a login, and each needs a permission.
- **Three roles** — Receptionists, Technicians and Managers, created by `setup_roles`.
- **A DRF API** — `patients` for staff with the right permission, and `my-appointments`
  and `my-reports`, where a logged-in patient sees **only their own** records.
- **Business logic in the right layer** — `Appointment.complete()` on the model
  (locks the row, then status + fee + payment together, once), booking in a service
  because it sends an email, query logic on the managers (`booked()`, `visible_to(user)`).
- **Background work** — Celery sends booking confirmations, and a reminder each morning
  for tomorrow's appointments.

## Requirements

- **Python 3.12, 3.13 or 3.14**
- The packages in `requirements.txt` (Django 5.2 LTS, DRF, Celery and the rest)
- PostgreSQL and Redis for production. Neither is needed to try it on your machine.

## Running it

```bash
git clone https://github.com/RizTech-Academy/nidaan.git
cd nidaan
python3 -m venv venv && source venv/bin/activate    # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env

python manage.py migrate
python manage.py setup_roles     # Receptionists, Technicians, Managers
python manage.py seed            # sample doctors, patients, appointments (deletes what is there)
python manage.py createsuperuser
python manage.py runserver
```

Then visit:

- `http://127.0.0.1:8000/` — log in, and you land on the page for your role
- `http://127.0.0.1:8000/admin/` — the admin (log in as your superuser)
- `http://127.0.0.1:8000/api/` — the API (browsable; requires login)

To try a role, add a user in the admin, tick **Staff status** and choose a group. To try
the patient's view, add a user with neither, and set that user on a patient.

If you ran a copy from before Django 5.2, delete `db.sqlite3` first: the project now has
its own user model, and an old database cannot be moved to it.

### With Docker

`docker compose up --build` starts PostgreSQL, Redis, the site, a Celery worker and Celery
Beat. It is for development: debug is on and the passwords are samples.

## Running the tests

```bash
python manage.py test
```

On SQLite one test is skipped: two threads completing the same appointment, which needs
row locks. Set `DATABASE_URL` to a PostgreSQL database to run it. GitHub Actions runs
everything on PostgreSQL with Python 3.12, 3.13 and 3.14 on every push.

The suite weights the risky paths the course stresses: money (completing twice records one
payment), the database constraints, and access (a patient sees only their own records, and
each role only its own pages).

## Project layout

```
config/            settings, root URLs, WSGI/ASGI, celery.py
accounts/          the user model
patients/          the clinic domain (one app)
  models.py        Doctor, Patient, Appointment, TestReport, Payment, and their querysets
  views.py         staff pages — thin, POST-redirect-GET
  services.py      booking, because it reaches outside our own models
  tasks.py         Celery tasks: confirmations and reminders
  forms.py         ModelForms, with the phone, time and scan checks
  admin.py         the admin configured as an ops tool
  api.py           PatientViewSet (staff), MyAppointmentViewSet and MyReportViewSet (patients)
  permissions.py   StaffModelPermissions, for the staff API
  tests.py         money, access, files, API and background work (factory_boy)
  management/commands/   seed (sample data) and setup_roles
templates/         the login page
Dockerfile         production image (gunicorn, collectstatic, not root)
compose.yml        the whole stack for development
.github/workflows/tests.yml   the tests, on every push
```

## Deploying

1. Set `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DATABASE_URL`, `REDIS_URL`, the
   `EMAIL_*` variables, and `DJANGO_MEDIA_ROOT` on a disk that survives a deploy. Leave
   `DJANGO_DEBUG` unset: it is off unless you turn it on.
2. Run `python manage.py check --deploy`, `migrate`, `setup_roles` and `collectstatic`
   (the `Dockerfile` runs `collectstatic`).
3. Start three processes: `gunicorn config.wsgi`, `celery -A config worker`, and exactly
   one `celery -A config beat`.
4. Point the host's health check at `/healthz/`.

HTTPS redirects, secure cookies and HSTS turn on when debug is off. The site must sit
behind a proxy that sets `X-Forwarded-Proto` itself, which hosting platforms do. HSTS
starts at one hour; raise `DJANGO_HSTS_SECONDS` once HTTPS has worked for some weeks.

---

Built for RizTech Academy. MIT licence: see `LICENSE`.
