from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import AuditLog

User = get_user_model()


@receiver(post_save, sender=User)
def log_user_created(sender, instance, created, raw=False, **kwargs):
    # raw=True means loaddata/fixtures: don't write side-effect rows then.
    if created and not raw:
        AuditLog.objects.create(user=instance, action="USER_CREATED")
