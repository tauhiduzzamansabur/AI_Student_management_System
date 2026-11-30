# Background task boundary for large CSV course imports. Progress is stored in
# cache and displayed by the import status pages.
try:
    from celery import shared_task
except ImportError:
    def shared_task(*d_args, **d_kwargs):
        def decorator(func):
            def delay(*args, **kwargs):
                return func(*args, **kwargs)
            func.delay = delay
            return func
        return decorator

import csv
import io
from django.core.cache import cache
from .models import Course, CourseAudit
import json

@shared_task(bind=True)
def process_courses_csv(self, job_id, csv_text, user_name):
    # store progress to cache using key
    key = f'course_import:{job_id}'
    cache.set(key, {'status': 'running', 'total': 0, 'processed': 0, 'created': 0, 'updated': 0, 'errors': [], 'message': ''}, None)
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = list(reader)
    total = len(rows)
    cache_data = cache.get(key) or {}
    cache_data.update({'total': total})
    cache.set(key, cache_data, None)
    created = 0
    updated = 0
    errors = []
    for i, row in enumerate(rows, start=1):
        try:
            code = (row.get('code') or '').strip().upper()
            title = (row.get('title') or '').strip()
            department = (row.get('department') or '').strip()
            section = (row.get('section') or '').strip()
            if not code or not title or not department:
                errors.append(f'Row {i}: missing required fields')
                continue
            if len(code) > 20 or len(title) > 200 or len(department) > 100:
                errors.append(f'Row {i}: field lengths exceed limits')
                continue
            course = Course.objects.filter(code=code).first()
            if course:
                old = {'code': course.code, 'title': course.title, 'department': course.department, 'section': course.section}
                course.title = title
                course.department = department
                course.section = section
                course.save()
                new = {'code': course.code, 'title': course.title, 'department': course.department, 'section': course.section}
                CourseAudit.objects.create(course_code=course.code, course_title=course.title, department=course.department, section=course.section, action='updated', performed_by=user_name, details=json.dumps({'from': old, 'to': new}))
                updated += 1
            else:
                course = Course.objects.create(code=code, title=title, department=department, section=section)
                CourseAudit.objects.create(course_code=course.code, course_title=course.title, department=course.department, section=course.section, action='created', performed_by=user_name, details=json.dumps({'created': True}))
                created += 1
        except Exception as ex:
            errors.append(f'Row {i}: {str(ex)}')
        finally:
            cache.set(key, {'status': 'running', 'total': total, 'processed': i, 'created': created, 'updated': updated, 'errors': errors[:50], 'message': ''}, None)
    cache.set(key, {'status': 'completed', 'total': total, 'processed': total, 'created': created, 'updated': updated, 'errors': errors[:50], 'message': f'Imported: {created} created, {updated} updated.'}, None)
    return {'created': created, 'updated': updated, 'errors': errors}
