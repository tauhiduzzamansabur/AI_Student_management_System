import os

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

try:
    from celery import Celery
except ImportError:
    Celery = None

app = None
if Celery is not None:
    app = Celery('AI_Student_Management_System')
    # Read broker URL from environment; default to Redis local
    app.conf.broker_url = os.environ.get('CELERY_BROKER_URL', 'redis://localhost:6379/0')
    app.conf.result_backend = os.environ.get('CELERY_RESULT_BACKEND', app.conf.broker_url)

    # Optional: configure task serialization and timezone
    app.conf.accept_content = ['json']
    app.conf.task_serializer = 'json'
    app.conf.result_serializer = 'json'
    app.conf.timezone = 'UTC'

    app.autodiscover_tasks()
