# Ensure Celery app is loaded when Django starts if available
try:
    from .celery import app as celery_app  # noqa
except Exception:
    # Celery is optional in local dev/testing; fall back if not installed or misconfigured
    celery_app = None

