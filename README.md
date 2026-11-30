# AI Student Management System

This Django project includes optional Redis/Celery support for background CSV imports and cached progress tracking.

## Required Packages

- Django
- Celery (optional, only needed for background task queue execution)
- Redis or a Redis-compatible service if using Redis-backed cache and Celery broker
- django-redis if USE_REDIS_CACHE=1

## Recommended Local Environment

Use the project's virtual environment before running commands:

powershell
cd D:\Projects\AI_Student_Management_System
.venv\Scripts\Activate.ps1


## Run the Django App

powershell
python manage.py runserver


## Optional Redis/Celery Configuration

The project supports the following environment variables:

- REDIS_URL (default: redis://127.0.0.1:6379/1)
- CELERY_BROKER_URL (default: REDIS_URL)
- CELERY_RESULT_BACKEND (default: REDIS_URL)
- USE_REDIS_CACHE=1 to enable Redis cache backend

### Example Startup

powershell
$env:REDIS_URL = 'redis://127.0.0.1:6379/1'
$env:CELERY_BROKER_URL = 'redis://127.0.0.1:6379/0'
$env:CELERY_RESULT_BACKEND = 'redis://127.0.0.1:6379/0'
$env:USE_REDIS_CACHE = '1'
python manage.py runserver


### Start Celery Worker

powershell
$env:CELERY_BROKER_URL = 'redis://127.0.0.1:6379/0'
$env:CELERY_RESULT_BACKEND = 'redis://127.0.0.1:6379/0'
.venv\Scripts\celery -A config worker --loglevel=info


## Notes

- The project currently falls back to an in-memory task path if Celery is not installed.
- If USE_REDIS_CACHE=1 but django-redis is missing, the project will continue using Django's LocMemCache.
- config/celery.py is intentionally optional to avoid startup failure when Celery is unavailable.
-