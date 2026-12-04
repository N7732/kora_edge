from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Platform foundation (F0): health checks, request IDs, JSON logging, error format."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'Core'
