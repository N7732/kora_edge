from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'Accounts'

    def ready(self):
        # Connect signal handlers (e.g. USER_CREATED audit log).
        from . import signals  # noqa: F401
