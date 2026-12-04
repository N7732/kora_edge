from django.conf import settings


def get_client_ip(request):
    """
    Return the client's IP address.

    X-Forwarded-For is set by the client and can be forged, so it is only
    trusted when the app runs behind a reverse proxy you control
    (set TRUST_X_FORWARDED_FOR=True in .env). The proxy appends the real
    client IP as the last entry, so that entry is used.
    """
    if getattr(settings, 'TRUST_X_FORWARDED_FOR', False):
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        if forwarded:
            return forwarded.split(',')[-1].strip()
    return request.META.get('REMOTE_ADDR') or None
