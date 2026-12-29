from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Our own user model, set before the first migration (see the user-model lesson)."""
    phone = models.CharField(max_length=15, blank=True)
