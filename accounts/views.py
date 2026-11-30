# HTTP boundary for the application: validates identity/permissions, coordinates
# model and service logic, then returns templates, redirects, JSON, or media.
from functools import wraps
import json
import csv
import io
import os
import threading
import uuid

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse as dj_reverse
from django.utils.dateparse import parse_date, parse_datetime
from django.utils import timezone
from django.db import models
from django.db.utils import OperationalError
from django.core.management import call_command
from django.shortcuts import render
from .models import AssignmentGrade, Student
from django.contrib import messages
from django.shortcuts import get_object_or_404
from django.shortcuts import render
from .models import Student
from django.core.files.base import ContentFile
import base64
import datetime as _dt
from .face_utils import (
    decode_base64_image,
    get_face_encoding_from_bytes,
    compare_encodings,
    FR_AVAILABLE,
    DEEPFACE_AVAILABLE,
    face_recognition,
    DeepFace,
    _np_image_from_pil,
)
import uuid

# Channels optional imports (guarded to avoid import errors when not installed)
try:
    from asgiref.sync import async_to_sync
    import importlib
    get_channel_layer = importlib.import_module('channels.layers').get_channel_layer
    CHANNELS_AVAILABLE = True
except Exception:
    async_to_sync = None
    get_channel_layer = None
    CHANNELS_AVAILABLE = False


from django.conf import settings

from .models import (
    Assignment,
    AcademicEnrollment,
    AssignmentGrade,
    AssignmentMark,
    AcademicPeriod,
    Exam,
    AttendanceRecord,
    Course,
    CourseResult,
    ExamResult,
    AttendanceSession,
    OnlineClass,
    PaperDrawing,
    Student,
    Submission,
    Teacher,
    TeacherNotification,
    CourseAudit,
    Payment
)
from .teacher import get_teacher_dashboard_context
from .chatbot import answer_project_question
from .student import get_active_academic_period, get_period_courses, get_published_course_grades, get_student_dashboard_context
from .grading import calculate_course_result, clear_student_ai_cache, refresh_student_course_results
from . import tasks
try:
    from PIL import Image as PilImage
except Exception:
    PilImage = None
import traceback
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen
 
 # In-memory job store for import progress (per-process)
IMPORT_JOBS = {}
IMPORT_JOBS_LOCK = threading.Lock()

COMMON_EMAIL_TYPO_DOMAINS = {
    "gmil.com",
    "gmial.com",
    "gmai.com",
    "yahoo.com",
    "yhaoo.com",
    "outlok.com",
    "hotmial.com",
    "hottmail.com",
    "liv.com",
    "maill.com",
    "protonmai.com",
    "iclod.com",
}


def _parse_local_datetime(value):
    parsed = parse_datetime((value or '').strip())
    if parsed and timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _initialize_attendance_session_records(session):
    """Create absent placeholders immediately for the session's enrolled roster."""
    attendance_date = timezone.localtime(session.start_time).date()
    for student in session.course.students.all():
        AttendanceRecord.objects.get_or_create(
            student=student,
            course=session.course,
            date=attendance_date,
            defaults={
                'present': False,
                'attendance_method': 'live_session',
                'remarks': 'Waiting for face verification.',
            },
        )


def is_valid_email_address(email):
    try:
        validate_email(email)
    except ValidationError:
        return False

    if "@" not in email:
        return False

    _, domain = email.rsplit("@", 1)
    normalized_domain = domain.lower().strip()

    if not normalized_domain or "." not in normalized_domain:
        return False

    return normalized_domain not in COMMON_EMAIL_TYPO_DOMAINS


def admin_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not request.user.is_superuser:
            return redirect('unauthorized')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def home(request):
    if not request.user.is_authenticated:
        return render(request, "home.html")

    if request.user.is_superuser:
        students = Student.objects.all().order_by("full_name")
        total_students = students.count()
        attendance_summary = []
        for student in students:
            # Admin reports must show a separate percentage for every enrolled course.
            for course in student.courses.all().order_by('code'):
                records = student.attendance_records.filter(course=course)
                if records.exists():
                    present_count = records.filter(present=True).count()
                    total_count = records.count()
                    attendance_summary.append({
                        'student_name': student.full_name,
                        'course_name': course.title,
                        'attendance_percentage': round((present_count / total_count) * 100, 1),
                    })

        result_summary = []
        for student in students:
            latest_result = student.course_results.order_by('-entered_on').first()
            if latest_result:
                result_summary.append({
                    'student_name': student.full_name,
                    'course_name': latest_result.course.title,
                    'grade_letter': latest_result.grade_letter or 'N/A',
                })

        admin_ai_insights = {
            'average_attendance': round(sum(item['attendance_percentage'] for item in attendance_summary) / len(attendance_summary), 1) if attendance_summary else 0,
            'average_score': round(sum(0 if item['grade_letter'] == 'N/A' else 0 for item in result_summary) / len(result_summary), 1) if result_summary else 0,
            'at_risk_count': 0,
            'risk_by_department': {},
            'at_risk_students': [],
        }

        return render(request, "home.html", {
            "students": students,
            "total_students": total_students,
            "attendance_summary": attendance_summary[:8],
            "result_summary": result_summary[:8],
            "admin_ai_insights": admin_ai_insights,
        })

    if request.user.is_staff:
        teacher_profile = Teacher.objects.filter(email=request.user.email).first()
        if not teacher_profile:
            return redirect('teacher_profile_setup')
        return render(request, "teacher_home.html", get_teacher_dashboard_context(teacher_profile))

    student_profile_id = request.session.get("verified_student_id")
    if not student_profile_id:
        return redirect("student_verify")
    try:
        student_profile = get_object_or_404(Student, id=student_profile_id)
    except OperationalError:
        # Attempt to apply missing migrations for accounts and retry (development convenience)
        try:
            call_command('migrate', 'accounts', verbosity=1)
        except Exception:
            pass
        student_profile = get_object_or_404(Student, id=student_profile_id)

    context = get_student_dashboard_context(student_profile)
    context["student"] = student_profile
    return render(request,"student_home.html",context)


@login_required
def send_teacher_notification(request):
    if request.method != 'POST':
        return redirect('home')
    teacher = Teacher.objects.filter(email=request.user.email).first()
    if not teacher:
        return redirect('unauthorized')
    course = get_object_or_404(Course, id=request.POST.get('course_id'), teacher=teacher)
    student = get_object_or_404(course.students.all(), id=request.POST.get('student_id'))
    assignment_id = request.POST.get('assignment_id')
    exam_id = request.POST.get('exam_id')
    assignment = get_object_or_404(Assignment, id=assignment_id, course=course) if assignment_id else None
    exam = get_object_or_404(Exam, id=exam_id, course=course) if exam_id else None
    if not assignment and not exam:
        messages.error(request, 'Select an assignment or exam before sending an alert.')
        return redirect('home')
    item_label = assignment.title if assignment else f'{exam.get_exam_type_display()} - {exam.title}'
    message = request.POST.get('message', '').strip() or f'Reminder: please submit your {"assignment" if assignment else "answer sheet"} for {item_label}.'
    TeacherNotification.objects.update_or_create(
        teacher=teacher,
        student=student,
        course=course,
        assignment=assignment,
        exam=exam,
        defaults={'message': message, 'is_read': False},
    )
    messages.success(request, f'Alert sent to {student.full_name}.')
    return redirect('home')


def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is None:
            User = get_user_model()
            student = Student.objects.filter(
                models.Q(email__iexact=username)
                | models.Q(student_id__iexact=username)
                | models.Q(full_name__iexact=username)
            ).first()
            if student:
                linked_user = User.objects.filter(email__iexact=student.email).first()
                if linked_user:
                    user = authenticate(request, username=linked_user.username, password=password)
        if user is not None:
            login(request, user)
            messages.success(request, "You are now logged in.")
            return redirect("home")
        messages.error(request, "Invalid username or password.")

    return render(request, "login.html")


def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
    return redirect("login")


def student_profile_setup(request):
    if not request.user.is_authenticated:
        return redirect('login')
    if request.user.is_staff or request.user.is_superuser:
        return redirect('home')

    existing_profile = Student.objects.filter(email=request.user.email).first()
    if existing_profile:
        return redirect('home')

    context = {
        'username': request.user.username,
        'email': request.user.email,
        'active_period': get_active_academic_period(),
        'error_message': None,
    }

    if request.method == 'POST':
        student_id = request.POST.get('student_id', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        phone = request.POST.get('phone', '').strip()
        date_of_birth = request.POST.get('date_of_birth', '').strip()
        department = request.POST.get('department', '').strip()
        active_period = get_active_academic_period()
        semester = str(active_period.semester)
        term = request.POST.get('term', 'fall').strip().lower()
        admission_date = request.POST.get('admission_date', '').strip()
        uploaded_image = request.FILES.get('face_image')

        if term not in dict(Student.TERM_CHOICES):
            term = 'fall'
        if not student_id or not full_name or not phone or not date_of_birth or not department or not admission_date:
            context['error_message'] = 'Please complete all required student profile fields.'
            return render(request, 'student_profile_setup.html', context)

        # Require a single uploaded reference image file for enrollment
        if not uploaded_image:
            context['error_message'] = 'Please upload a reference face image file when setting up your profile.'
            return render(request, 'student_profile_setup.html', context)

        try:
            front_bytes = uploaded_image.read()
            front_encoding, _ = get_face_encoding_from_bytes(
                front_bytes,
                allow_confirmed_crop=request.POST.get('face_detection_confirmed') == '1',
            )
            left_encoding = None
            right_encoding = None
            left_bytes = None
            right_bytes = None
        except Exception as ex:
            context['error_message'] = 'Unable to process the uploaded image: ' + str(ex)
            return render(request, 'student_profile_setup.html', context)

        if not front_encoding:
            context['error_message'] = 'No face was detected in that image. Use the live camera, face the camera directly, improve lighting, and keep only one face visible.'
            return render(request, 'student_profile_setup.html', context)

        student = Student.objects.create(
            student_id=student_id,
            full_name=full_name,
            email=request.user.email,
            phone=phone,
            date_of_birth=date_of_birth,
            department=department,
            semester=semester,
            term=active_period.term,
            admission_date=admission_date,
        )

        try:
            # Save front/reference image and encoding. Left/right optional.
            student.face_image.save(
                f"{student.student_id}_face_front.jpg",
                ContentFile(front_bytes),
                save=False,
            )
            student.face_encoding = front_encoding
            if left_bytes and left_encoding:
                student.face_image_left.save(
                    f"{student.student_id}_face_left.jpg",
                    ContentFile(left_bytes),
                    save=False,
                )
                student.face_encoding_left = left_encoding
            if right_bytes and right_encoding:
                student.face_image_right.save(
                    f"{student.student_id}_face_right.jpg",
                    ContentFile(right_bytes),
                    save=False,
                )
                student.face_encoding_right = right_encoding
            student.save()
        except Exception as ex:
            student.delete()
            context['error_message'] = 'Failed to enroll face: ' + str(ex)
            return render(request, 'student_profile_setup.html', context)

        messages.success(request, 'Student profile created successfully and face is enrolled.')
        return redirect('home')

    return render(request, 'student_profile_setup.html', context)


@login_required
def student_face_enroll(request):
    """Enroll or update student's face encoding. Expects POST with an uploaded image file (`image`)."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'}, status=400)

    verified_student_id = request.session.get('verified_student_id')
    student = Student.objects.filter(id=verified_student_id).first() if verified_student_id else None
    if not student:
        student = Student.objects.filter(email=request.user.email).first()
    if not student:
        return JsonResponse({'status': 'error', 'message': 'Student profile not found'}, status=404)

    image_file = request.FILES.get('image')
    if not image_file:
        return JsonResponse({'status': 'error', 'message': 'Please upload an image file (use device upload).' }, status=400)

    try:
        img_bytes = image_file.read()
    except Exception:
        return JsonResponse({'status': 'error', 'message': 'Invalid image file'}, status=400)

    try:
        encoding, backend = get_face_encoding_from_bytes(
            img_bytes,
            allow_confirmed_crop=request.POST.get('face_detection_confirmed') == '1',
        )
    except RuntimeError as ex:
        return JsonResponse({'status': 'error', 'message': str(ex)}, status=500)

    if not encoding:
        return JsonResponse({'status': 'error', 'message': 'No face detected in the image'}, status=400)

    # save image file
    try:
        filename = f"{student.student_id}_face.jpg"
        student.face_image.save(filename, ContentFile(img_bytes), save=False)
        student.face_encoding = encoding
        student.save()
    except Exception as ex:
        return JsonResponse({'status': 'error', 'message': 'Failed to save face data: ' + str(ex)}, status=500)

    return JsonResponse({'status': 'success', 'message': 'Face enrolled', 'backend': backend})


@admin_required
def admin_face_enroll(request, student_id):
    student = get_object_or_404(Student, id=student_id)
    if request.method == 'POST':
        image_file = request.FILES.get('image')
        if not image_file:
            return JsonResponse({'status': 'error', 'message': 'Please capture or upload an image.'}, status=400)
        image_bytes = image_file.read()
        try:
            encoding, backend = get_face_encoding_from_bytes(
                image_bytes,
                allow_confirmed_crop=request.POST.get('face_detection_confirmed') == '1',
            )
        except RuntimeError as ex:
            return JsonResponse({'status': 'error', 'message': str(ex)}, status=400)
        if not encoding:
            return JsonResponse({'status': 'error', 'message': 'No face was detected. Use one clear, front-facing face.'}, status=400)
        student.face_image.save(
            f'{student.student_id}_face_admin.jpg',
            ContentFile(image_bytes),
            save=False,
        )
        student.face_encoding = encoding
        student.save(update_fields=['face_image', 'face_encoding'])
        return JsonResponse({'status': 'success', 'message': f'Face enrolled for {student.full_name}.', 'backend': backend})
    return render(request, 'admin_face_enroll.html', {
        'student': student,
        'students_without_face': Student.objects.filter(face_encoding__isnull=True).order_by('full_name'),
    })


@login_required
def verify_attendance(request):
    """Verify student's face for an active AttendanceSession. POST params: session_id, image (base64 or file)"""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'}, status=400)

    session_id = request.POST.get('session_id')
    image_file = request.FILES.get('image')

    if not session_id or not image_file:
        return JsonResponse({'status': 'error', 'message': 'session_id and image file required'}, status=400)

    # require client-side liveness confirmation
    liveness = request.POST.get('liveness') or request.POST.get('liveness_passed')
    if not liveness or str(liveness) != '1':
        return JsonResponse({'status': 'error', 'message': 'Liveness check not passed'}, status=400)

    session = None
    from .models import AttendanceSession, AttendanceRecord
    try:
        session = AttendanceSession.objects.filter(session_id=session_id, is_active=True).first()
    except Exception:
        session = None

    if not session or not session.attendance_is_open:
        return JsonResponse({'status': 'error', 'message': 'Attendance session not found or inactive'}, status=404)

    verified_student_id = request.session.get('verified_student_id')
    student = Student.objects.filter(id=verified_student_id).first() if verified_student_id else None
    if not student:
        student = Student.objects.filter(email=request.user.email).first()
    if not student:
        return JsonResponse({'status': 'error', 'message': 'Student profile not found'}, status=404)

    # check enrollment
    if not student.courses.filter(id=session.course.id).exists():
        return JsonResponse({'status': 'error', 'message': 'You are not enrolled in this course'}, status=403)

    try:
        img_bytes = image_file.read()
    except Exception:
        return JsonResponse({'status': 'error', 'message': 'Invalid image file'}, status=400)

    try:
        candidate_encoding, backend = get_face_encoding_from_bytes(
            img_bytes,
            allow_confirmed_crop=request.POST.get('face_detection_confirmed') == '1',
        )
    except RuntimeError as ex:
        return JsonResponse({'status': 'error', 'message': str(ex)}, status=500)

    if not candidate_encoding:
        return JsonResponse({'status': 'error', 'message': 'No face detected in the image'}, status=400)

    known_templates = []
    if student.face_encoding:
        known_templates.append(('front', student.face_encoding))
    if student.face_encoding_left:
        known_templates.append(('left', student.face_encoding_left))
    if student.face_encoding_right:
        known_templates.append(('right', student.face_encoding_right))

    if not known_templates:
        return JsonResponse({'status': 'error', 'message': 'No enrolled face for this student'}, status=400)

    if backend.startswith('opencv_'):
        # Haar/grayscale vectors detect face shape but do not identify a person reliably.
        # Never use that fallback to grant attendance; it must fail closed as Absent.
        AttendanceRecord.objects.update_or_create(
            student=student,
            course=session.course,
            date=timezone.localtime(session.start_time).date(),
            defaults={
                'present': False,
                'attendance_method': 'face_recognition',
                'remarks': 'A reliable identity face-matching backend is unavailable.',
            },
        )
        return JsonResponse({
            'status': 'error',
            'matched': False,
            'attendance_recorded': True,
            'message': 'Face could not be verified safely. Attendance marked absent.',
            'backend': backend,
        }, status=403)

    best_distance = None
    matched = False
    matched_pose = None
    distances = {}

    # configurable tolerance
    tolerance = getattr(settings, 'FACE_MATCH_TOLERANCE', 0.6)
    for pose_name, known_encoding in known_templates:
        distance, is_match = compare_encodings(known_encoding, candidate_encoding, tolerance=tolerance)
        distances[pose_name] = distance
        if best_distance is None or distance < best_distance:
            best_distance = distance
            matched_pose = pose_name
        if is_match:
            matched = True
            break

    # Log the attempt (best effort). Save candidate image for admin review.
    try:
        from .models import FaceMatchLog
        log = FaceMatchLog.objects.create(
            student=student,
            session=session,
            distance=best_distance,
            matched=matched,
            backend=backend,
            details=json.dumps({'distances': distances, 'matched_pose': matched_pose})
        )
        try:
            if img_bytes:
                fname = f"{student.student_id}_attempt_{uuid.uuid4().hex}.jpg"
                log.candidate_image.save(fname, ContentFile(img_bytes), save=True)
        except Exception:
            # ignore image save failures
            pass
    except Exception:
        pass

    if not matched:
        # A failed face match is an explicit absence, so later reports do not count it as missing data.
        AttendanceRecord.objects.update_or_create(
            student=student,
            course=session.course,
            date=timezone.localtime(session.start_time).date(),
            defaults={
                'present': False,
                'attendance_method': 'face_recognition',
                'remarks': 'Face did not match the registered face.',
            },
        )
        return JsonResponse({
            'status': 'error',
            'matched': False,
            'attendance_recorded': True,
            'message': 'Face not matched. Attendance marked absent.',
            'distances': distances,
            'backend': backend
        }, status=403)

    # mark attendance for today
    today = _dt.date.today()
    record, created = AttendanceRecord.objects.get_or_create(
        student=student,
        course=session.course,
        date=today,
        defaults={'present': True, 'attendance_method': 'face_recognition'}
    )
    if not created:
        record.present = True
        record.attendance_method = 'face_recognition'
        record.save()
    for exam_result in ExamResult.objects.filter(student=student, course=session.course):
        exam_result.refresh_grade()
        active_period = get_active_academic_period(student)
        calculate_course_result(
            student, session.course, active_period.academic_year,
            active_period.semester, active_period.term,
        )

    # notify teacher via channels (if available)
    if CHANNELS_AVAILABLE:
        try:
            channel_layer = get_channel_layer()
            payload = {
                'student_id': student.student_id,
                'name': student.full_name,
                'status': 'present',
                'course': session.course.code,
                'date': str(today),
            }
            async_to_sync(channel_layer.group_send)(
                f'attendance_{session.session_id}',
                {
                    'type': 'attendance_update',
                    'payload': payload,
                }
            )
        except Exception:
            # don't block on notification failures
            pass

    return JsonResponse({
        'status': 'success',
        'matched': True,
        'attendance_recorded': True,
        'message': 'Face matched. Attendance confirmed.',
        'distance': best_distance,
        'matched_pose': matched_pose,
    })


@admin_required
def enrolled_student_list(request):

    students = Student.objects.filter(
        courses__isnull=False
    ).prefetch_related(
        'courses'
    ).distinct()

    context = {
        "students": students
    }

    return render(request, "enrolled_student_list.html", context)


@admin_required
def admin_user_password_reset(request):
    User = get_user_model()
    users = User.objects.filter(is_superuser=False).order_by('username')
    selected_user = None
    error_message = None

    user_id = request.GET.get("user_id") if request.method == "GET" else request.POST.get("user_id")
    if user_id:
        selected_user = User.objects.filter(id=user_id, is_superuser=False).first()

    if request.method == "POST":
        if not selected_user:
            error_message = "Please select a valid user to manage."
        else:
            new_username = request.POST.get("new_username", "").strip()
            new_email = request.POST.get("new_email", "").strip()
            new_password = request.POST.get("new_password", "").strip()
            confirm_password = request.POST.get("confirm_password", "").strip()
            updated = False

            if new_username and new_username != selected_user.username:
                if User.objects.filter(username__iexact=new_username).exclude(id=selected_user.id).exists():
                    error_message = "That username is already taken by another account."
                else:
                    selected_user.username = new_username
                    updated = True

            if not error_message and new_email and new_email != selected_user.email:
                if User.objects.filter(email__iexact=new_email).exclude(id=selected_user.id).exists():
                    error_message = "That email is already taken by another account."
                else:
                    selected_user.email = new_email
                    updated = True

            if not error_message and new_password:
                if new_password != confirm_password:
                    error_message = "New passwords do not match."
                else:
                    selected_user.set_password(new_password)
                    updated = True

            if not error_message:
                if not updated:
                    error_message = "No changes submitted. Update the username, email, or password to save changes."
                else:
                    selected_user.save()
                    messages.success(request, f"Account for {selected_user.username} has been updated.")
                    return redirect(f"{request.path}?user_id={selected_user.id}")

    context = {
        "users": users,
        "selected_user": selected_user,
        "error_message": error_message,
    }
    return render(request, "admin_user_password_reset.html", context)


def teacher_profile_setup(request):
    if not request.user.is_authenticated:
        return redirect('login')
    if not request.user.is_staff or request.user.is_superuser:
        return redirect('home')

    existing_profile = Teacher.objects.filter(email=request.user.email).first()
    if existing_profile:
        return redirect('home')

    context = {
        'username': request.user.username,
        'email': request.user.email,
        'error_message': None,
    }

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        phone = request.POST.get('phone', '').strip()
        department = request.POST.get('department', '').strip()

        if not full_name or not phone or not department:
            context['error_message'] = 'Please complete all required teacher profile fields.'
            return render(request, 'teacher_profile_setup.html', context)

        Teacher.objects.create(
            full_name=full_name,
            email=request.user.email,
            phone=phone,
            department=department,
        )
        messages.success(request, 'Teacher profile created successfully.')
        return redirect('home')

    return render(request, 'teacher_profile_setup.html', context)


def register(request):
    if request.user.is_authenticated:
        return redirect("home")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        full_name = request.POST.get("full_name", "").strip()
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "").strip()
        confirm_password = request.POST.get("confirm_password", "").strip()
        role = request.POST.get("role", "student")

        context = {
            "username": username,
            "full_name": full_name,
            "email": email,
            "role": role,
            "error_message": None,
        }

        if not username or not full_name or not email or not password or not confirm_password:
            context["error_message"] = "Please fill in all fields."
            return render(request, "register.html", context)

        if password != confirm_password:
            context["error_message"] = "Passwords do not match."
            return render(request, "register.html", context)

        if role == "admin":
            context["error_message"] = "Admin registration is restricted. Please ask an existing administrator to create an admin account."
            return render(request, "register.html", context)

        User = get_user_model()
        if User.objects.filter(username=username).exists():
            context["error_message"] = "Username is already taken."
            return render(request, "register.html", context)

        if role == "student":
            # Require a single uploaded image file for student registration (students upload an existing photo)
            uploaded_image = request.FILES.get('face_image')
            if not uploaded_image:
                context["error_message"] = "Please upload a reference face image file when registering as a student."
                return render(request, "register.html", context)

            try:
                front_bytes = uploaded_image.read()
                front_encoding, _ = get_face_encoding_from_bytes(
                    front_bytes,
                    allow_confirmed_crop=request.POST.get('face_detection_confirmed') == '1',
                )
                left_bytes = None
                right_bytes = None
                left_encoding = None
                right_encoding = None
            except Exception as ex:
                context["error_message"] = "Unable to process the uploaded image: " + str(ex)
                return render(request, "register.html", context)

            if not front_encoding:
                context["error_message"] = "Uploaded image did not detect a face. Please upload a clear frontal photo."
                return render(request, "register.html", context)

            student_record = Student.objects.filter(
                student_id=username,
                email__iexact=email,
                full_name__iexact=full_name
            ).first()
            if not student_record:
                context["error_message"] = (
                    "Student registration requires matching admin student records. "
                    "Use your student ID, full name, and email exactly as entered by the administrator."
                )
                return render(request, "register.html", context)

        is_staff = True if role == "teacher" else False
        user = User.objects.create_user(username=username, email=email, password=password)
        user.is_staff = is_staff
        user.save()

        if role == "student":
            try:
                student_record.face_image.save(f"{student_record.student_id}_face_front.jpg", ContentFile(front_bytes), save=False)
                student_record.face_encoding = front_encoding
                if left_bytes and left_encoding:
                    student_record.face_image_left.save(f"{student_record.student_id}_face_left.jpg", ContentFile(left_bytes), save=False)
                    student_record.face_encoding_left = left_encoding
                if right_bytes and right_encoding:
                    student_record.face_image_right.save(f"{student_record.student_id}_face_right.jpg", ContentFile(right_bytes), save=False)
                    student_record.face_encoding_right = right_encoding
                student_record.save()
            except Exception as ex:
                user.delete()
                context["error_message"] = "Failed to enroll face during registration: " + str(ex)
                return render(request, "register.html", context)

        messages.success(request, "Registration successful. You can now log in.")
        return redirect("login")

    return render(request, "register.html")


class ProfileEmailPasswordResetForm(PasswordResetForm):
    """Allow reset requests to resolve the email stored on the user profile."""

    def get_users(self, email):
        User = get_user_model()
        profile_emails = set(Student.objects.filter(email__iexact=email).values_list('email', flat=True))
        profile_emails.update(Teacher.objects.filter(email__iexact=email).values_list('email', flat=True))
        users = User.objects.filter(email__iexact=email, is_active=True)
        if profile_emails:
            users = users | User.objects.filter(email__in=profile_emails, is_active=True)
            users = users | User.objects.filter(username__in=Student.objects.filter(email__in=profile_emails).values_list('student_id', flat=True), is_active=True)
        return users.distinct()


def unauthorized(request):
    return render(request, "unauthorized.html")


@login_required
def teacher_attendance(request):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')

    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    selected_course = None
    students = []
    selected_section = ''
    sections = []

    if request.method == 'POST':
        course_id = request.POST.get('course_id')
        selected_section = request.POST.get('section', '').strip()
        action = request.POST.get('action') or ('save' if request.POST.getlist('student_ids') else 'load')

        if course_id:
            selected_course = get_object_or_404(courses, id=course_id)
            sections = [selected_course.section] if selected_course.section else []
            if selected_section and selected_course.section and selected_section.lower() != selected_course.section.lower():
                students = []
            else:
                students = list(selected_course.students.all())

        if action == 'save':
            if not selected_course:
                messages.error(request, 'Please select a course before saving attendance.')
                return redirect('teacher_attendance')
            date_value = request.POST.get('date') or None
            if not date_value:
                messages.error(request, 'Please select an attendance date before saving.')
                return redirect('teacher_attendance')
            student_ids = request.POST.getlist('student_ids')
            present_values = request.POST.getlist('present')
            remarks_values = request.POST.getlist('remarks')
            for index, student_id in enumerate(student_ids):
                student = selected_course.students.filter(id=student_id).first()
                if not student:
                    continue
                present = student_id in present_values
                remark = remarks_values[index] if index < len(remarks_values) else ''
                AttendanceRecord.objects.update_or_create(
                    student=student,
                    course=selected_course,
                    date=parse_date(date_value) or date_value,
                    defaults={'present': present, 'remarks': remark},
                )
                active_period = get_active_academic_period(student)
                calculate_course_result(
                    student, selected_course, active_period.academic_year,
                    active_period.semester, active_period.term, teacher_profile,
                )
            messages.success(request, 'Attendance saved successfully.')
            return redirect('teacher_attendance')
        if action == 'start_session':
            if not course_id:
                messages.error(request, 'Please select a course to start attendance.')
                return redirect('teacher_attendance')
            selected_course = get_object_or_404(courses, id=course_id)
            scheduled_start = _parse_local_datetime(request.POST.get('scheduled_start'))
            scheduled_end = _parse_local_datetime(request.POST.get('scheduled_end'))
            if scheduled_start and scheduled_end and scheduled_end <= scheduled_start:
                messages.error(request, 'Attendance end time must be after its start time.')
                return redirect('teacher_attendance')
            session_id = str(uuid.uuid4())
            attendance_session = AttendanceSession.objects.create(
                session_id=session_id,
                course=selected_course,
                teacher=teacher_profile,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                is_active=True,
            )
            _initialize_attendance_session_records(attendance_session)
            messages.success(request, f'Attendance session started: {session_id}')
            return redirect('teacher_attendance')

    active_sessions = AttendanceSession.objects.filter(course__in=courses, is_active=True)

    context = {
        'teacher': teacher_profile,
        'courses': courses,
        'selected_course': selected_course,
        'students': students,
        'selected_section': selected_section,
        'sections': sections,
        'active_sessions': active_sessions,
        'active_course_ids': set(active_sessions.values_list('course_id', flat=True)),
    }
    return render(request, 'teacher_attendance.html', context)


@login_required
def teacher_attendance_live(request, session_id):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')
    session = None
    from .models import AttendanceSession
    session = AttendanceSession.objects.filter(session_id=session_id, teacher=teacher_profile).first()
    if not session:
        return redirect('teacher_attendance')
    # Backfill sessions created before immediate attendance initialization was added.
    _initialize_attendance_session_records(session)
    attendance_date = timezone.localtime(session.start_time).date()
    # Build the full roster first so students who have not submitted are visible as Absent live.
    records = {
        record.student_id: record
        for record in AttendanceRecord.objects.filter(course=session.course, date=attendance_date)
    }
    attendance_rows = [
        {
            'student': student,
            'status': 'Present' if records.get(student.id) and records[student.id].present else 'Absent',
        }
        for student in session.course.students.all().order_by('full_name')
    ]
    context = {
        'teacher': teacher_profile,
        'session': session,
        'attendance_date': attendance_date,
        'attendance_rows': attendance_rows,
    }
    return render(request, 'teacher_attendance_live.html', context)


@login_required
def online_classes(request):
    if request.user.is_staff:
        teacher = Teacher.objects.filter(email=request.user.email).first()
        if not teacher:
            return redirect('teacher_profile_setup')
        courses = Course.objects.filter(teacher=teacher).order_by('code')
        classes = OnlineClass.objects.filter(teacher=teacher).select_related('course')
        if request.method == 'POST':
            title = request.POST.get('title', '').strip()
            course = courses.filter(id=request.POST.get('course_id')).first()
            start = _parse_local_datetime(request.POST.get('scheduled_start'))
            end = _parse_local_datetime(request.POST.get('scheduled_end'))
            if not title or not course or not start or not end or end <= start:
                messages.error(request, 'Enter a title, assigned course, and a valid time range.')
            else:
                OnlineClass.objects.create(
                    title=title,
                    course=course,
                    teacher=teacher,
                    scheduled_start=start,
                    scheduled_end=end,
                )
                messages.success(request, 'Online class scheduled for enrolled students.')
                return redirect('online_classes')
        return render(request, 'online_classes.html', {'teacher': teacher, 'courses': courses, 'classes': classes})

    student = Student.objects.filter(email=request.user.email).first()
    verified_id = request.session.get('verified_student_id')
    if verified_id:
        student = Student.objects.filter(id=verified_id).first() or student
    if not student:
        return redirect('student_verify')
    classes = OnlineClass.objects.filter(course__in=student.courses.all()).select_related('course', 'teacher')
    return render(request, 'online_classes.html', {'student': student, 'classes': classes})


@login_required
def online_class_room(request, class_id):
    online_class = get_object_or_404(OnlineClass.objects.select_related('course', 'teacher'), id=class_id)
    now = timezone.now()
    within_schedule = online_class.scheduled_start <= now <= online_class.scheduled_end
    if request.user.is_staff:
        teacher = Teacher.objects.filter(email=request.user.email).first()
        if not teacher or online_class.teacher_id != teacher.id:
            return redirect('unauthorized')
        role = 'teacher'
        if request.method == 'POST':
            action = request.POST.get('action')
            if action == 'start' and not within_schedule:
                messages.error(request, 'This class can only be started during its scheduled time.')
                return redirect('online_class_room', class_id=online_class.id)
            online_class.is_live = action == 'start'
            online_class.save(update_fields=['is_live'])
            return redirect('online_class_room', class_id=online_class.id)
    else:
        student = Student.objects.filter(email=request.user.email).first()
        verified_id = request.session.get('verified_student_id')
        if verified_id:
            student = Student.objects.filter(id=verified_id).first() or student
        if not student or not student.courses.filter(id=online_class.course_id).exists():
            return redirect('unauthorized')
        role = 'student'
    class_access = within_schedule and online_class.is_live
    return render(request, 'online_class_room.html', {
        'online_class': online_class,
        'role': role,
        'within_schedule': within_schedule,
        'class_access': class_access,
    })


@login_required
def online_class_recording(request, class_id):
    online_class = get_object_or_404(OnlineClass, id=class_id)
    teacher = Teacher.objects.filter(email=request.user.email).first() if request.user.is_staff else None
    student = None if teacher else Student.objects.filter(email=request.user.email).first()
    if not teacher:
        verified_id = request.session.get('verified_student_id')
        if verified_id:
            student = Student.objects.filter(id=verified_id).first() or student
    is_class_teacher = bool(teacher and online_class.teacher_id == teacher.id)
    is_enrolled_student = bool(student and student.courses.filter(id=online_class.course_id).exists())

    if not is_class_teacher and not is_enrolled_student:
        return JsonResponse({'error': 'Not authorized'}, status=403)
    if request.method == 'POST':
        if not is_class_teacher:
            return JsonResponse({'error': 'Only the assigned teacher can upload a recording.'}, status=403)
        recording = request.FILES.get('recording')
        if not recording:
            return JsonResponse({'error': 'Recording file is required.'}, status=400)
        online_class.recording = recording
        online_class.save(update_fields=['recording'])
        return JsonResponse({'status': 'success', 'url': online_class.recording.url})
    if not online_class.recording:
        return JsonResponse({'error': 'No recording is available.'}, status=404)
    return redirect(online_class.recording.url)


@login_required
def end_attendance_session(request, session_id):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return JsonResponse({'status': 'error', 'message': 'Not authorized'}, status=403)
    from .models import AttendanceSession
    session = AttendanceSession.objects.filter(session_id=session_id, teacher=teacher_profile, is_active=True).first()
    if not session:
        return JsonResponse({'status': 'error', 'message': 'Session not found or already closed'}, status=404)
    attendance_date = timezone.localtime(session.start_time).date()
    # Closing a session finalizes every roster member who has no Present/Absent row yet.
    existing_student_ids = set(
        AttendanceRecord.objects.filter(course=session.course, date=attendance_date)
        .values_list('student_id', flat=True)
    )
    absent_students = []
    for student in session.course.students.all():
        if student.id not in existing_student_ids:
            AttendanceRecord.objects.create(
                student=student,
                course=session.course,
                date=attendance_date,
                present=False,
                attendance_method='live_session',
                remarks='Face verification was not completed.',
            )
            absent_students.append(student)
    session.is_active = False
    session.end_time = timezone.now()
    session.save()

    # notify group that session closed
    if CHANNELS_AVAILABLE:
        try:
            channel_layer = get_channel_layer()
            for student in absent_students:
                async_to_sync(channel_layer.group_send)(
                    f'attendance_{session.session_id}',
                    {
                        'type': 'attendance_update',
                        'payload': {
                            'student_id': student.student_id,
                            'name': student.full_name,
                            'status': 'absent',
                            'course': session.course.code,
                            'date': str(attendance_date),
                        },
                    },
                )
            payload = {'session_id': session.session_id, 'status': 'closed'}
            async_to_sync(channel_layer.group_send)(
                f'attendance_{session.session_id}',
                {
                    'type': 'attendance_update',
                    'payload': payload,
                }
            )
        except Exception:
            pass

    return JsonResponse({'status': 'success', 'message': 'Session closed'})


@login_required
def attendance_session_status(request, session_id):
    """Return the current roster status for live attendance polling."""
    session = AttendanceSession.objects.select_related('course', 'teacher').filter(
        session_id=session_id,
    ).first()
    if not session:
        return JsonResponse({'status': 'error', 'message': 'Session not found'}, status=404)

    teacher = Teacher.objects.filter(email=request.user.email).first()
    student = Student.objects.filter(email=request.user.email).first()
    verified_id = request.session.get('verified_student_id')
    if verified_id:
        student = Student.objects.filter(id=verified_id).first() or student
    is_teacher = bool(teacher and session.teacher_id == teacher.id)
    is_student = bool(student and session.course.students.filter(id=student.id).exists())
    if not is_teacher and not is_student:
        return JsonResponse({'status': 'error', 'message': 'Not authorized'}, status=403)

    # Also backfill an already-open session if it was created before this update.
    _initialize_attendance_session_records(session)
    attendance_date = timezone.localtime(session.start_time).date()
    records = {
        record.student_id: record
        for record in AttendanceRecord.objects.filter(course=session.course, date=attendance_date)
    }
    students = session.course.students.all().order_by('full_name') if is_teacher else [student]
    return JsonResponse({
        'status': 'success',
        'session_id': session.session_id,
        'is_active': session.is_active,
        'course_id': session.course_id,
        'course': f'{session.course.code} - {session.course.title}',
        'date': str(attendance_date),
        'rows': [
            {
                'student_id': roster_student.student_id,
                'name': roster_student.full_name,
                'status': 'Present' if records.get(roster_student.id) and records[roster_student.id].present else 'Absent',
                'recorded': roster_student.id in records,
            }
            for roster_student in students
        ],
    })


@admin_required
def face_match_logs(request):
    """Admin view: list recent FaceMatchLog entries with actions."""
    from .models import FaceMatchLog
    logs = FaceMatchLog.objects.select_related('student', 'session').all()[:200]
    context = {'logs': logs}
    return render(request, 'face_match_logs.html', context)


@admin_required
def resolve_face_match_log(request, log_id):
    """Admin action to resolve a FaceMatchLog: mark present/absent or toggle matched flag."""
    from .models import FaceMatchLog, AttendanceRecord
    log = get_object_or_404(FaceMatchLog, id=log_id)
    action = request.POST.get('action')
    mark_present = request.POST.get('mark_present')

    if action == 'toggle_matched':
        log.matched = not log.matched
        log.save()
        return redirect('face_match_logs')

    # mark attendance explicitly
    if mark_present is not None:
        present = str(mark_present) in ('1', 'true', 'True', 'on')
        student = log.student
        session = log.session
        if student and session:
            today = _dt.date.today()
            AttendanceRecord.objects.update_or_create(
                student=student,
                course=session.course,
                date=today,
                defaults={'present': present, 'attendance_method': 'manual_review'}
            )
            log.matched = present
            log.details = (log.details or '') + f"\nadmin_mark_present={present}"
            log.save()
    return redirect('face_match_logs')


@login_required
def face_diagnostic(request):
    """Simple diagnostic endpoint: upload an image and get EXIF, size, and face detection info.

    GET: shows a small upload form.
    POST: accepts file 'image' and returns JSON with diagnostics.
    """
    result = {'success': False}
    if request.method == 'POST':
        image_file = request.FILES.get('image')
        if not image_file:
            result['error'] = 'No image file uploaded (use form field `image`).'
            return JsonResponse(result, status=400)
        try:
            data = image_file.read()
            pil = PilImage.open(io.BytesIO(data))
            # apply EXIF transpose for consistent orientation
            try:
                from PIL import ImageOps
                pil = ImageOps.exif_transpose(pil)
            except Exception:
                pass
            width, height = pil.size
            exif = {}
            try:
                exif_raw = pil._getexif() or {}
                for k, v in exif_raw.items():
                    exif[str(k)] = str(v)
            except Exception:
                exif = {}

            result.update({'success': True, 'width': width, 'height': height, 'exif_keys': list(exif.keys())})

            # try to get face encodings and locations if face_recognition available
            try:
                if FR_AVAILABLE:
                    img_np = face_recognition.load_image_file(io.BytesIO(data))
                    locations = face_recognition.face_locations(img_np)
                    encs = face_recognition.face_encodings(img_np, locations)
                    result['backend'] = 'face_recognition'
                    result['face_count'] = len(locations)
                    result['locations'] = [list(map(int, loc)) for loc in locations]
                    # include a small fingerprint of the first encoding for debugging
                    if encs:
                        result['first_encoding_sample'] = encs[0][:6]
                elif DEEPFACE_AVAILABLE:
                    # DeepFace represent returns embedding but not locations; include embedding length
                    img_np = _np_image_from_pil(pil)
                    emb = DeepFace.represent(img_np, model_name='Facenet', enforce_detection=False)
                    result['backend'] = 'deepface'
                    # emb can be nested; try to get length
                    try:
                        if isinstance(emb, list) and emb and isinstance(emb[0], dict) and 'embedding' in emb[0]:
                            result['embedding_length'] = len(emb[0]['embedding'])
                        elif isinstance(emb, list) and all(isinstance(x, (int, float)) for x in emb):
                            result['embedding_length'] = len(emb)
                    except Exception:
                        pass
                else:
                    result['note'] = 'No face backend (face_recognition or DeepFace) available on server.'
            except Exception as ex:
                result['face_error'] = str(ex)
                result['face_trace'] = traceback.format_exc()

            return JsonResponse(result)
        except Exception as ex:
            result['error'] = str(ex)
            result['trace'] = traceback.format_exc()
            return JsonResponse(result, status=500)

    # GET -> render form
    return render(request, 'face_diagnose.html', {})


@login_required
def teacher_results(request):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')

    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    selected_course = None
    students = []
    selected_section = ''
    sections = []
    active_period = get_active_academic_period()

    if request.method == 'POST':
        course_id = request.POST.get('course_id')
        selected_section = request.POST.get('section', '').strip()
        action = request.POST.get('action') or ('save' if request.POST.getlist('student_ids') else 'load')

        if course_id:
            selected_course = get_object_or_404(courses, id=course_id)
            sections = [selected_course.section] if selected_course.section else []
            if selected_section and selected_course.section and selected_section.lower() != selected_course.section.lower():
                students = []
            else:
                students = list(selected_course.students.all())

        if action == 'save':
            if not selected_course:
                messages.error(request, 'Please select a course before saving results.')
                return redirect('teacher_results')
            student_ids = request.POST.getlist('student_ids')
            marks_obtained = request.POST.getlist('marks_obtained')
            total_marks = request.POST.getlist('total_marks')
            grade_letters = request.POST.getlist('grade_letter')
            remarks_values = request.POST.getlist('remarks')
            for index, student_id in enumerate(student_ids):
                student = selected_course.students.filter(id=student_id).first()
                if not student:
                    continue
                obtained = float(marks_obtained[index]) if index < len(marks_obtained) and marks_obtained[index] else 0
                total = float(total_marks[index]) if index < len(total_marks) and total_marks[index] else 0
                grade = grade_letters[index] if index < len(grade_letters) else ''
                remark = remarks_values[index] if index < len(remarks_values) else ''
                CourseResult.objects.update_or_create(
                    student=student,
                    course=selected_course,
                    academic_year=active_period.academic_year,
                    semester=active_period.semester,
                    term=active_period.term,
                    defaults={
                        'marks_obtained': obtained,
                        'total_marks': total,
                        'grade_letter': grade,
                        'remarks': remark,
                        'teacher': teacher_profile,
                    },
                )
            messages.success(request, 'Course results saved successfully.')
            return redirect('teacher_results')

    context = {
        'teacher': teacher_profile,
        'courses': courses,
        'selected_course': selected_course,
        'students': students,
        'selected_section': selected_section,
        'sections': sections,
        'term_choices': Student.TERM_CHOICES,
        'active_period': active_period,
    }
    return render(request, 'teacher_results.html', context)


@login_required
def teacher_assignments(request):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')

    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    active_period = get_active_academic_period()
    selected_course = None
    students = []
    selected_section = ''
    sections = []
    assignments = list(Assignment.objects.filter(course__in=courses, academic_period=active_period).select_related('course').order_by('course__code', 'due_date', 'title'))
    submissions = []
    selected_assignment = None

    if request.method == 'POST':
        course_id = request.POST.get('course_id')
        selected_section = request.POST.get('section', '').strip()
        action = request.POST.get('action') or ('save' if request.POST.getlist('student_ids') else 'load')

        if course_id:
            selected_course = get_object_or_404(courses, id=course_id)
            assignment_id = request.POST.get('assignment_id')
            if assignment_id:
                selected_assignment = get_object_or_404(
                    Assignment, id=assignment_id, course=selected_course,
                )
            sections = [selected_course.section] if selected_course.section else []
            if selected_section and selected_course.section and selected_section.lower() != selected_course.section.lower():
                students = []
            else:
                students = list(selected_course.students.all())
            assignments = list(selected_course.assignments.filter(academic_period=active_period).order_by('due_date', 'title'))
            submissions_query = selected_course.submissions.filter(academic_period=active_period, submission_type='assignment')
            if selected_assignment:
                submissions_query = submissions_query.filter(assignment=selected_assignment)
            submissions = list(submissions_query.select_related(
                'student', 'assignment', 'assignment_mark'
            ).all())
            if selected_assignment:
                submitted_student_ids = {submission.student_id for submission in submissions}
                students = [student for student in students if student.id in submitted_student_ids]
            for student in students:
                grade_query = AssignmentGrade.objects.filter(
                    student=student,
                    course=selected_course,
                )
                if selected_assignment:
                    grade_query = grade_query.filter(assignment_name=selected_assignment.title)
                student.existing_assignment_grade = grade_query.order_by('-date', '-id').first()

        if action == 'delete_assignment':
            if not selected_course:
                messages.error(request, 'Select the assignment course before deleting it.')
                return redirect('teacher_assignments')
            assignment = get_object_or_404(selected_course.assignments, id=request.POST.get('assignment_id'))
            assignment.delete()
            messages.success(request, 'Assignment deleted successfully.')
            return redirect('teacher_assignments')

        if action == 'mark_submission':
            if not selected_course:
                messages.error(request, 'Please select the submission course before marking work.')
                return redirect('teacher_assignments')
            submission = get_object_or_404(
                Submission.objects.select_related('assignment'),
                id=request.POST.get('submission_id'),
                course=selected_course,
            )
            if selected_assignment and submission.assignment_id != selected_assignment.id:
                messages.error(request, 'This submission does not belong to the selected assignment.')
                return redirect('teacher_assignments')
            try:
                marks = float(request.POST.get('marks', '0'))
                max_marks = float(request.POST.get('max_marks', '100'))
            except (TypeError, ValueError):
                messages.error(request, 'Marks must be valid numbers.')
                return redirect('teacher_assignments')
            if max_marks <= 0 or marks < 0 or marks > max_marks:
                messages.error(request, 'Marks must be between zero and the maximum marks.')
                return redirect('teacher_assignments')
            is_correct_value = request.POST.get('is_correct')
            is_correct = True if is_correct_value == 'correct' else False if is_correct_value == 'wrong' else None
            feedback = request.POST.get('feedback', '').strip()
            AssignmentMark.objects.update_or_create(
                submission=submission,
                defaults={
                    'marks': marks,
                    'is_correct': is_correct,
                    'feedback': feedback,
                    'checked_by': teacher_profile,
                },
            )
            if submission.submission_type == 'assignment':
                AssignmentGrade.objects.update_or_create(
                    submission=submission,
                    defaults={
                        'student': submission.student,
                        'course': submission.course,
                        'assignment_name': submission.assignment.title if submission.assignment else submission.title,
                        'score': marks,
                        'max_score': max_marks,
                        'date': timezone.localdate(),
                        'due_date': submission.assignment.due_date if submission.assignment else None,
                        'teacher': teacher_profile,
                    },
                )
                active_period = get_active_academic_period(submission.student)
                calculate_course_result(
                    submission.student, submission.course, active_period.academic_year,
                    active_period.semester, active_period.term, teacher_profile,
                )
                for exam_result in ExamResult.objects.filter(student=submission.student, course=submission.course):
                    exam_result.refresh_grade()
            else:
                exam_type = request.POST.get('exam_type') or 'mid_term'
                if exam_type not in dict(ExamResult.EXAM_TYPES):
                    messages.error(request, 'Choose a valid examination type.')
                    return redirect('teacher_assignments')
                submission.exam_type = exam_type
                submission.save(update_fields=['exam_type'])
                active_period = get_active_academic_period(submission.student)
                ExamResult.objects.update_or_create(
                    student=submission.student,
                    course=submission.course,
                    academic_year=active_period.academic_year,
                    semester=active_period.semester,
                    term=active_period.term,
                    exam_type=exam_type,
                    defaults={
                        'marks_obtained': marks,
                        'total_marks': max_marks,
                        'remarks': feedback,
                        'teacher': teacher_profile,
                    },
                )
                exam_result = ExamResult.objects.get(
                    student=submission.student,
                    course=submission.course,
                    academic_year=active_period.academic_year,
                    semester=active_period.semester,
                    term=active_period.term,
                    exam_type=exam_type,
                )
                exam_result.refresh_grade()
            messages.success(request, 'Submission marked and academic records updated.')
            return redirect('teacher_assignments')

        if action == 'create_assignment':
            if not selected_course:
                messages.error(request, 'Please select a course before creating an assignment.')
                return redirect('teacher_assignments')
            title = request.POST.get('title', '').strip()
            description = request.POST.get('description', '').strip()
            due_date = request.POST.get('due_date', '').strip()
            if not (title and due_date):
                messages.error(request, 'Please provide an assignment title and due date.')
                return redirect('teacher_assignments')
            assignment = Assignment.objects.create(
                course=selected_course,
                title=title,
                description=description,
                due_date=parse_date(due_date) or due_date,
                file=request.FILES.get('assignment_file'),
            )
            messages.success(request, 'Assignment created successfully.')
            return redirect('teacher_assignments')

        if action == 'save':
            if not selected_course:
                messages.error(request, 'Please select a course before saving assignment marks.')
                return redirect('teacher_assignments')
            assignment_name = request.POST.get('assignment_name', '').strip()
            date_value = request.POST.get('date', '').strip()
            due_date_value = request.POST.get('due_date', '').strip()
            if not (assignment_name and date_value):
                messages.error(request, 'Please provide an assignment name and date before saving marks.')
                return redirect('teacher_assignments')
            student_ids = request.POST.getlist('student_ids')
            scores = request.POST.getlist('score')
            max_scores = request.POST.getlist('max_score')
            attachment = request.FILES.get('attachment')
            for index, student_id in enumerate(student_ids):
                student = selected_course.students.filter(id=student_id).first()
                if not student:
                    continue
                score = float(scores[index]) if index < len(scores) and scores[index] else 0
                max_score = float(max_scores[index]) if index < len(max_scores) and max_scores[index] else 100
                AssignmentGrade.objects.create(
                    student=student,
                    course=selected_course,
                    assignment_name=assignment_name,
                    score=score,
                    max_score=max_score,
                    date=parse_date(date_value) or date_value,
                    due_date=parse_date(due_date_value) if due_date_value else None,
                    attachment=attachment,
                    teacher=teacher_profile,
                )
                active_period = get_active_academic_period(student)
                calculate_course_result(
                    student, selected_course, active_period.academic_year,
                    active_period.semester, active_period.term, teacher_profile,
                )
            messages.success(request, 'Assignment marks saved successfully.')
            return redirect('teacher_assignments')

    context = {
        'teacher': teacher_profile,
        'courses': courses,
        'selected_course': selected_course,
        'students': students,
        'selected_section': selected_section,
        'sections': sections,
        'assignments': assignments,
        'submissions': submissions,
        'selected_assignment': selected_assignment,
    }
    return render(request, 'teacher_assignments.html', context)


@login_required
def submission_review(request, submission_id):
    submission = get_object_or_404(
        Submission.objects.select_related('student', 'course', 'assignment', 'assignment_mark'),
        id=submission_id,
    )
    if request.user.is_staff:
        teacher = Teacher.objects.filter(email=request.user.email).first()
        allowed = teacher and submission.course.teacher_id == teacher.id
        viewer_role = 'teacher'
    else:
        student = Student.objects.filter(email=request.user.email).first()
        verified_id = request.session.get('verified_student_id')
        if verified_id:
            student = Student.objects.filter(id=verified_id).first() or student
        allowed = student and submission.student_id == student.id
        viewer_role = 'student'
    if not allowed:
        return redirect('unauthorized')
    if request.method == 'POST' and viewer_role == 'teacher':
        if request.POST.get('action') != 'save_drawing':
            return JsonResponse({'status': 'error', 'message': 'Invalid drawing action.'}, status=400)
        try:
            strokes = json.loads(request.POST.get('strokes', '[]'))
        except (TypeError, ValueError):
            return JsonResponse({'status': 'error', 'message': 'Invalid drawing data.'}, status=400)
        if not isinstance(strokes, list):
            return JsonResponse({'status': 'error', 'message': 'Invalid drawing data.'}, status=400)
        PaperDrawing.objects.update_or_create(
            submission=submission,
            defaults={'teacher': teacher, 'strokes': strokes},
        )
        return JsonResponse({'status': 'success', 'message': 'Drawing saved for the student.'})
    return render(request, 'submission_review.html', {
        'submission': submission,
        'viewer_role': viewer_role,
        'drawing': getattr(submission, 'paper_drawing', None),
        'file_exists': bool(
            submission.uploaded_file
            and submission.uploaded_file.storage.exists(submission.uploaded_file.name)
        ),
    })


@login_required
def teacher_exams(request):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')

    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    selected_course = None
    students = []
    selected_section = ''
    sections = []
    submissions = []
    active_period = get_active_academic_period()
    exams = list(Exam.objects.filter(course__in=courses, academic_period=active_period, is_open=True).select_related('course'))
    selected_exam = None

    if request.method == 'POST':
        course_id = request.POST.get('course_id')
        selected_section = request.POST.get('section', '').strip()
        action = request.POST.get('action') or ('save' if request.POST.getlist('student_ids') else 'load')

        if course_id:
            selected_course = get_object_or_404(courses, id=course_id)
            exams = list(selected_course.exams.filter(academic_period=active_period, is_open=True))
            exam_id = request.POST.get('exam_id')
            if exam_id:
                selected_exam = get_object_or_404(Exam, id=exam_id, course=selected_course)
            sections = [selected_course.section] if selected_course.section else []
            if selected_section and selected_course.section and selected_section.lower() != selected_course.section.lower():
                students = []
            else:
                students = list(selected_course.students.all())
            submission_query = selected_course.submissions.filter(
                academic_period=active_period,
                submission_type='answer_sheet',
            )
            if selected_exam:
                submission_query = submission_query.filter(exam=selected_exam)
            else:
                submission_query = submission_query.filter(exam_type=request.POST.get('exam_type', 'mid_term'))
            submissions = list(submission_query.select_related('student', 'assignment_mark', 'exam').all())
            exam_results = ExamResult.objects.filter(
                student__in=[submission.student_id for submission in submissions],
                course=selected_course,
                academic_year=active_period.academic_year,
                semester=active_period.semester,
                term=active_period.term,
                exam_type=selected_exam.exam_type if selected_exam else request.POST.get('exam_type', 'mid_term'),
            )
            exam_results_by_student = {result.student_id: result for result in exam_results}
            for submission in submissions:
                submission.existing_exam_result = exam_results_by_student.get(submission.student_id)
            selected_exam_type = selected_exam.exam_type if selected_exam else request.POST.get('exam_type', 'mid_term')
            for student in students:
                student.existing_exam_result = ExamResult.objects.filter(
                    student=student,
                    course=selected_course,
                    exam_type=selected_exam_type,
                    academic_year=active_period.academic_year,
                    semester=active_period.semester,
                    term=active_period.term,
                ).first()

        if action == 'delete_exam':
            if not selected_course:
                messages.error(request, 'Select the exam course before deleting it.')
                return redirect('teacher_exams')
            exam = get_object_or_404(selected_course.exams, id=request.POST.get('exam_id'))
            exam.delete()
            messages.success(request, 'Exam deleted successfully.')
            return redirect('teacher_exams')

        if action == 'create_exam':
            if not selected_course:
                messages.error(request, 'Select a course before creating an exam.')
                return redirect('teacher_exams')
            title = request.POST.get('title', '').strip()
            exam_type = request.POST.get('exam_type', '').strip()
            if not title or exam_type not in dict(Exam.EXAM_TYPES):
                messages.error(request, 'Provide an exam title and choose Mid Term or Final Term.')
                return redirect('teacher_exams')
            Exam.objects.create(
                course=selected_course, teacher=teacher_profile, title=title,
                exam_type=exam_type,
                instructions=request.POST.get('instructions', '').strip(),
                file=request.FILES.get('exam_file'),
                due_date=parse_date(request.POST.get('due_date', '').strip()),
            )
            messages.success(request, 'Exam created. Students can now submit answer sheets.')
            return redirect('teacher_exams')

        if action == 'mark_submission':
            if not selected_course:
                messages.error(request, 'Please select a course before marking an answer sheet.')
                return redirect('teacher_exams')
            exam_type = selected_exam.exam_type if selected_exam else request.POST.get('exam_type', 'mid_term')
            submission = get_object_or_404(
                Submission.objects.select_related('student', 'course'),
                id=request.POST.get('submission_id'),
                course=selected_course,
                submission_type='answer_sheet',
                exam_type=exam_type,
            )
            try:
                marks = float(request.POST.get('marks', '0'))
                total_marks = float(request.POST.get('total_marks', '100'))
            except (TypeError, ValueError):
                messages.error(request, 'Marks must be valid numbers.')
                return redirect('teacher_exams')
            if total_marks <= 0 or marks < 0 or marks > total_marks:
                messages.error(request, 'Marks must be between zero and the maximum marks.')
                return redirect('teacher_exams')
            feedback = request.POST.get('feedback', '').strip()
            AssignmentMark.objects.update_or_create(
                submission=submission,
                defaults={'marks': marks, 'feedback': feedback, 'checked_by': teacher_profile},
            )
            ExamResult.objects.update_or_create(
                student=submission.student,
                course=selected_course,
                academic_year=active_period.academic_year,
                semester=active_period.semester,
                term=active_period.term,
                exam_type=exam_type,
                defaults={
                    'marks_obtained': marks,
                    'total_marks': total_marks,
                    'remarks': feedback,
                    'teacher': teacher_profile,
                },
            )
            exam_result = ExamResult.objects.get(
                student=submission.student, course=selected_course,
                academic_year=active_period.academic_year,
                semester=active_period.semester,
                term=active_period.term, exam_type=exam_type,
            )
            exam_result.refresh_grade()
            calculate_course_result(
                submission.student, selected_course, active_period.academic_year,
                active_period.semester, active_period.term, teacher_profile,
            )
            messages.success(request, 'Answer sheet marked and exam result updated.')
            return redirect('teacher_exams')

        if action == 'save':
            if not selected_course:
                messages.error(request, 'Please select a course before saving exam results.')
                return redirect('teacher_exams')
            exam_type = request.POST.get('exam_type', 'mid_term')
            student_ids = request.POST.getlist('student_ids')
            marks_obtained = request.POST.getlist('marks_obtained')
            total_marks = request.POST.getlist('total_marks')
            grade_letters = request.POST.getlist('grade_letter')
            remarks_values = request.POST.getlist('remarks')
            for index, student_id in enumerate(student_ids):
                student = selected_course.students.filter(id=student_id).first()
                if not student:
                    continue
                obtained = float(marks_obtained[index]) if index < len(marks_obtained) and marks_obtained[index] else 0
                total = float(total_marks[index]) if index < len(total_marks) and total_marks[index] else 0
                grade = grade_letters[index] if index < len(grade_letters) else ''
                remark = remarks_values[index] if index < len(remarks_values) else ''
                ExamResult.objects.update_or_create(
                    student=student,
                    course=selected_course,
                    academic_year=active_period.academic_year,
                    semester=active_period.semester,
                    term=active_period.term,
                    exam_type=exam_type,
                    defaults={
                        'marks_obtained': obtained,
                        'total_marks': total,
                        'grade_letter': grade,
                        'remarks': remark,
                        'teacher': teacher_profile,
                    },
                )
                calculate_course_result(
                    student, selected_course, active_period.academic_year,
                    active_period.semester, active_period.term, teacher_profile,
                )
                ExamResult.objects.get(
                    student=student,
                    course=selected_course,
                    academic_year=active_period.academic_year,
                    semester=active_period.semester,
                    term=active_period.term,
                    exam_type=exam_type,
                ).refresh_grade()
            messages.success(request, 'Exam results saved successfully.')
            return redirect('teacher_exams')

    context = {
        'teacher': teacher_profile,
        'courses': courses,
        'selected_course': selected_course,
        'students': students,
        'selected_section': selected_section,
        'sections': sections,
        'submissions': submissions,
        'active_period': active_period,
        'exams': exams,
        'selected_exam': selected_exam,
    }
    return render(request, 'teacher_exams.html', context)


@login_required
def student_academic_report(request):
    verified_student_id = request.session.get("verified_student_id")
    student_profile = Student.objects.filter(id=verified_student_id).first() if verified_student_id else None
    if not student_profile:
        student_profile = Student.objects.filter(email=request.user.email).first()
    if not student_profile:
        return redirect('student_profile_setup')

    active_period = get_active_academic_period(student_profile)
    enrolled_courses = get_period_courses(student_profile, active_period)
    refresh_student_course_results(student_profile, active_period)
    current_semester = active_period.semester
    current_term = active_period.term
    attendance_records = AttendanceRecord.objects.filter(student=student_profile, course__in=enrolled_courses, academic_period=active_period).select_related('course')
    course_results = CourseResult.objects.filter(
        student=student_profile,
        course__in=enrolled_courses,
        academic_year=active_period.academic_year,
        semester=current_semester,
        term=current_term,
    ).select_related('course')
    assignment_grades = AssignmentGrade.objects.filter(
        student=student_profile,
        course__in=enrolled_courses,
        academic_period=active_period,
    ).select_related('course', 'submission__assignment_mark')
    submissions = Submission.objects.filter(student=student_profile, academic_period=active_period).select_related('course')
    exam_results = ExamResult.objects.filter(
        student=student_profile,
        course__in=enrolled_courses,
        academic_year=active_period.academic_year,
        semester=current_semester,
        term=current_term,
    ).select_related('course')
    if not exam_results.exists() and not course_results.exists():
        # Read legacy records only when the active period has no stored result.
        exam_results = ExamResult.objects.filter(
            student=student_profile,
            course__in=enrolled_courses,
            semester=1,
            term='fall',
        ).select_related('course')

    GRADE_SCALE = [
        {'min': 80, 'max': 100, 'grade': 'A+', 'cgpa_point': 4.00},
        {'min': 70, 'max': 79.99, 'grade': 'A', 'cgpa_point': 3.70},
        {'min': 60, 'max': 69.99, 'grade': 'B', 'cgpa_point': 3.00},
        {'min': 50, 'max': 59.99, 'grade': 'C', 'cgpa_point': 2.50},
        {'min': 40, 'max': 49.99, 'grade': 'D', 'cgpa_point': 2.00},
        {'min': 0, 'max': 39.99, 'grade': 'F', 'cgpa_point': 0.00},
    ]

    def grade_from_percentage(value):
        if value is None:
            return None, None
        for entry in GRADE_SCALE:
            if entry['min'] <= value <= entry['max']:
                return entry['grade'], entry['cgpa_point']
        return 'F', 0.00

    course_result_rows = []
    semester_cgpa_points = []
    for course in enrolled_courses:
        course_attendance_records = attendance_records.filter(course=course)
        attendance_total = course_attendance_records.count()
        attendance_percentage = round(
            course_attendance_records.filter(present=True).count() / attendance_total * 100,
            2,
        ) if attendance_total else 0

        course_assignments = assignment_grades.filter(course=course)
        assignment_average = round(
            sum(item.percentage for item in course_assignments) / course_assignments.count(),
            2,
        ) if course_assignments.exists() else 0
        required_assignments = Assignment.objects.filter(course=course)
        graded_assignment_names = {item.assignment_name.strip().lower() for item in course_assignments}
        all_assignments_graded = all(
            assignment.title.strip().lower() in graded_assignment_names
            for assignment in required_assignments
        )

        mid_result = exam_results.filter(course=course, exam_type='mid_term').order_by('-entered_on', '-id').first()
        final_result = exam_results.filter(course=course, exam_type='final_term').order_by('-entered_on', '-id').first()

        course_percentage = None
        course_grade = None
        course_cgpa = None
        if (
            mid_result and final_result and course_assignments.exists() and attendance_total
            and all_assignments_graded
        ):
            weighted_total = 0.0
            weighted_total += attendance_percentage * 0.10
            weighted_total += assignment_average * 0.10
            if mid_result:
                weighted_total += mid_result.percentage * 0.40
            if final_result:
                weighted_total += final_result.percentage * 0.40
            course_percentage = round(weighted_total, 2)
            course_grade, course_cgpa = grade_from_percentage(course_percentage)

        legacy_result = course_results.filter(course=course).first()
        if course_percentage is None and legacy_result:
            course_percentage = round(legacy_result.percentage, 2)
            course_grade, course_cgpa = grade_from_percentage(course_percentage)

        course_result_rows.append({
            'course': course,
            'result': legacy_result,
            'computed_percentage': course_percentage,
            'computed_grade': course_grade,
            'computed_cgpa': course_cgpa,
        })
        if course_percentage is not None:
            semester_cgpa_points.append(course_cgpa if course_cgpa is not None else 0.0)

    sgpa = round(sum(semester_cgpa_points) / len(semester_cgpa_points), 2) if semester_cgpa_points else 0
    historical_periods = {}
    for result in CourseResult.objects.filter(student=student_profile, course__in=enrolled_courses):
        grade, point = grade_from_percentage(result.percentage)
        historical_periods.setdefault((result.academic_year, result.semester, result.term), []).append(point)
    historical_periods[(active_period.academic_year, current_semester, current_term)] = semester_cgpa_points
    semester_gpas = [sum(points) / len(points) for points in historical_periods.values() if points]
    cgpa = round(sum(semester_gpas) / len(semester_gpas), 2) if semester_gpas else 0
    cgpa_percentage = round(cgpa * 25, 2) if cgpa else 0
    semester_history = []
    running_points = []
    for period_key in sorted(historical_periods):
        points = historical_periods[period_key]
        period_sgpa = round(sum(points) / len(points), 2) if points else 0
        running_points.extend(points)
        period_cgpa = round(sum(running_points) / len(running_points), 2) if running_points else 0
        academic_year, semester, term = period_key
        semester_history.append({
            'academic_year': academic_year,
            'semester': semester,
            'term': 'Summer' if term == 'summer' else 'Fall',
            'course_count': len(points),
            'sgpa': period_sgpa,
            'cgpa': period_cgpa,
        })
    semester_history.reverse()

    context = {
        'student': student_profile,
        'enrolled_courses': enrolled_courses,
        'current_semester': current_semester,
        'current_term': current_term,
        'active_period': active_period,
        'attendance_records': attendance_records,
        'course_results': course_results,
        'course_result_rows': course_result_rows,
        'assignment_grades': assignment_grades,
        'submissions': submissions,
        'exam_results': exam_results,
        'cgpa': cgpa,
        'sgpa': sgpa,
        'cgpa_percentage': cgpa_percentage,
        'semester_history': semester_history,
    }
    return render(request, 'student_academic_report.html', context)


@login_required
def student_submissions(request):

    verified_student_id = request.session.get("verified_student_id")
    student = None

    if verified_student_id:
        student = get_object_or_404(Student, id=verified_student_id)
    else:
        student = Student.objects.filter(email=request.user.email).first()
        if student:
            request.session['verified_student_id'] = student.id

    if not student and request.method == "POST":
        course_id = request.POST.get("course_id")
        if course_id:
            course = Course.objects.filter(id=course_id).first()
            if course:
                teacher_profile = Teacher.objects.filter(email=request.user.email).first()
                if teacher_profile and course.teacher == teacher_profile:
                    enrolled_students = list(course.students.all())
                    if len(enrolled_students) == 1:
                        student = enrolled_students[0]
                    else:
                        student_id = request.POST.get("student_id")
                        if student_id:
                            student = course.students.filter(id=student_id).first()

    if not student:
        return redirect("student_profile_setup")

    active_period = get_active_academic_period(student)
    courses = get_period_courses(student, active_period)
    submissions = student.submissions.select_related(
        'course', 'assignment', 'assignment_mark',
    ).filter(academic_period=active_period).all()
    assignments = Assignment.objects.filter(course__in=courses, academic_period=active_period).order_by('course__code', 'due_date', 'title')
    exams = Exam.objects.filter(course__in=courses, academic_period=active_period, is_open=True).order_by('course__code', 'due_date', 'title')

    if request.method == "POST":

        course_id = request.POST.get("course_id")
        submission_type = request.POST.get("submission_type")
        exam_type = request.POST.get("exam_type") if submission_type == 'answer_sheet' else None
        exam_id = request.POST.get('exam_id') if submission_type == 'answer_sheet' else None
        title = request.POST.get("title") or ''
        uploaded_file = request.FILES.get("uploaded_file")
        assignment_id = request.POST.get("assignment_id")

        if not uploaded_file:
            messages.error(request, "Please choose a file to upload.")
            return redirect("student_submissions")

        allowed_extensions = {'.pdf', '.doc', '.docx', '.jpg', '.jpeg'}
        file_extension = os.path.splitext(uploaded_file.name)[1].lower()
        if file_extension not in allowed_extensions:
            messages.error(request, "Only PDF, DOC, DOCX, JPG, and JPEG files are allowed.")
            return redirect("student_submissions")

        course = get_object_or_404(
            Course,
            id=course_id
        )

        # Security check:
        # student can only submit for enrolled courses
        if course not in courses:
            messages.error(
                request,
                "You are not enrolled in this course."
            )
            return redirect(
                "student_submissions"
            )

        assignment = None
        if submission_type == "assignment" and assignment_id:
            assignment = Assignment.objects.filter(course=course, id=assignment_id).first()
            if not assignment:
                messages.error(request, "Please select a valid assignment for this course.")
                return redirect("student_submissions")

        exam = None
        if submission_type == 'answer_sheet':
            exam = Exam.objects.filter(id=exam_id, course=course, is_open=True).first()
            if not exam:
                messages.error(request, 'Please select an active exam created by your teacher.')
                return redirect('student_submissions')
            exam_type = exam.exam_type
            title = title or exam.title

        submission = Submission.objects.create(
            student=student,
            course=course,
            assignment=assignment,
            exam=exam,
            submission_type=submission_type,
            exam_type=exam_type,
            title=title,
            uploaded_file=uploaded_file
        )

        TeacherNotification.objects.filter(
            student=student,
            course=course,
            assignment=assignment,
            exam=exam,
        ).delete()


        messages.success(
            request,
            "Submission uploaded successfully."
        )


        return redirect(
            "student_submissions"
        )



    context = {
        "student": student,
        "courses": courses,
        "submissions": submissions,
        "assignments": assignments,
        "exams": exams,
    }


    return render(
        request,
        "student_submissions.html", context
    )

@login_required
def course_detail(request, course_id):
    student_id = request.session.get("verified_student_id")
    if not student_id:
        return redirect('student_verify')

    student_profile = get_object_or_404(Student, id=student_id)    

    course = student_profile.courses.filter(id=course_id).first()
    if not course:
        return redirect('home')

    attendance_records = AttendanceRecord.objects.filter(student=student_profile, course=course).order_by('-date')
    assignment_grades = AssignmentGrade.objects.filter(student=student_profile, course=course).order_by('-date')
    exam_results = ExamResult.objects.filter(student=student_profile, course=course).order_by('-entered_on')
    submissions = Submission.objects.filter(student=student_profile, course=course).order_by('-submitted_on')

    attendance_percentage = 0
    if attendance_records.exists():
        present_count = attendance_records.filter(present=True).count()
        total_count = attendance_records.count()
        attendance_percentage = round((present_count / total_count) * 100, 1) if total_count else 0

    context = {
        'student': student_profile,
        'course': course,
        'attendance_records': attendance_records,
        'assignment_grades': assignment_grades,
        'exam_results': exam_results,
        'submissions': submissions,
        'attendance_percentage': attendance_percentage,
    }
    return render(request, 'course_detail.html', context)


@login_required
def teacher_course_detail(request, course_id):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')

    course = Course.objects.filter(id=course_id, teacher=teacher_profile).first()
    if not course:
        return redirect('home')

    students = list(course.students.all())
    attendance_records = AttendanceRecord.objects.filter(course=course).select_related('student').order_by('-date')
    assignment_grades = AssignmentGrade.objects.filter(course=course).select_related('student').order_by('-date')
    exam_results = ExamResult.objects.filter(course=course).select_related('student').order_by('-entered_on')
    submissions = Submission.objects.filter(course=course).select_related('student').order_by('-submitted_on')
    assignments = course.assignments.all()

    context = {
        'teacher': teacher_profile,
        'course': course,
        'students': students,
        'attendance_records': attendance_records,
        'assignment_grades': assignment_grades,
        'exam_results': exam_results,
        'submissions': submissions,
        'assignments': assignments,
    }
    return render(request, 'teacher_course_detail.html', context)


@login_required
def teacher_student_profile(request, student_id):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile and not request.user.is_superuser:
        return redirect('teacher_profile_setup')

    if request.user.is_superuser:
        student = get_object_or_404(Student, id=student_id)
        courses = student.courses.all().order_by('code')
    else:
        teacher_courses = Course.objects.filter(teacher=teacher_profile)
        student = get_object_or_404(Student, id=student_id, courses__in=teacher_courses)
        courses = student.courses.filter(teacher=teacher_profile).order_by('code')
    attendance_records = AttendanceRecord.objects.filter(
        student=student,
        course__in=courses,
    ).select_related('course').order_by('-date')
    assignment_grades = AssignmentGrade.objects.filter(
        student=student,
        course__in=courses,
    ).select_related('course').order_by('-date')
    exam_results = ExamResult.objects.filter(
        student=student,
        course__in=courses,
    ).select_related('course').order_by('-entered_on')
    attendance_total = attendance_records.count()
    attendance_percentage = round(
        attendance_records.filter(present=True).count() / attendance_total * 100,
        1,
    ) if attendance_total else 0
    average_marks = round(
        sum(grade.percentage for grade in assignment_grades) / assignment_grades.count(),
        1,
    ) if assignment_grades.exists() else 0
    grade_scale = (
        (80, 'A+', 4.00),
        (70, 'A', 3.70),
        (60, 'B', 3.00),
        (50, 'C', 2.50),
        (40, 'D', 2.00),
        (0, 'F', 0.00),
    )
    course_summaries = []
    current_points = []
    for course in courses:
        course_attendance = attendance_records.filter(course=course)
        attendance_percentage = (
            course_attendance.filter(present=True).count() / course_attendance.count() * 100
            if course_attendance.exists() else 0
        )
        course_assignments = assignment_grades.filter(course=course)
        assignment_average = (
            sum(item.percentage for item in course_assignments) / course_assignments.count()
            if course_assignments.exists() else 0
        )
        mid_exam = exam_results.filter(
            course=course, semester=student.semester, term=student.term, exam_type='mid_term'
        ).order_by('-entered_on', '-id').first()
        final_exam = exam_results.filter(
            course=course, semester=student.semester, term=student.term, exam_type='final_term'
        ).order_by('-entered_on', '-id').first()
        if mid_exam or final_exam:
            final_total = round(
                attendance_percentage * 0.10
                + assignment_average * 0.10
                + (mid_exam.percentage * 0.40 if mid_exam else 0)
                + (final_exam.percentage * 0.40 if final_exam else 0),
                2,
            )
            grade, point = next((item[1], item[2]) for item in grade_scale if final_total >= item[0])
            current_points.append(point)
        else:
            final_total = None
            grade = None
        course_summaries.append({
            'course': course,
            'final_total': final_total,
            'grade': grade,
        })
    sgpa = round(sum(current_points) / len(current_points), 2) if current_points else 0
    historical_periods = {}
    historical_years = {}
    for result in CourseResult.objects.filter(student=student, course__in=courses):
        point = next((item[2] for item in grade_scale if result.percentage >= item[0]), 0.00)
        historical_periods.setdefault((result.semester, result.term), []).append(point)
        historical_years[(result.semester, result.term)] = result.academic_year
    historical_periods[(student.semester, student.term)] = current_points
    semester_gpas = [sum(points) / len(points) for points in historical_periods.values() if points]
    cgpa = round(sum(semester_gpas) / len(semester_gpas), 2) if semester_gpas else 0
    overall_final_average = round(sgpa * 25, 2) if sgpa else 0
    semester_sgpas = [
        {
            'semester': semester,
            'term': dict(Student.TERM_CHOICES).get(term, term.title()),
            'academic_year': historical_years.get((semester, term), timezone.now().year),
            'sgpa': round(sum(points) / len(points), 2),
        }
        for (semester, term), points in sorted(historical_periods.items())
        if points
    ]

    context = {
        'teacher': teacher_profile,
        'student': student,
        'courses': courses,
        'payments': Payment.objects.filter(student=student).order_by('-created_at'),
        'attendance_records': attendance_records,
        'assignment_grades': assignment_grades,
        'exam_results': exam_results,
        'attendance_percentage': attendance_percentage,
        'average_marks': average_marks,
        'course_summaries': course_summaries,
        'overall_final_average': overall_final_average,
        'sgpa': sgpa,
        'cgpa': cgpa,
        'semester_sgpas': semester_sgpas,
    }
    return render(request, 'teacher_student_profile.html', context)


@login_required
def manage_courses(request):
    # Require explicit permission to add courses
    if not request.user.has_perm('accounts.add_course'):
        return redirect('unauthorized')
    courses = Course.objects.all().order_by('code')
    teachers = Teacher.objects.all().order_by('full_name')
    if request.method == 'POST':
        course_id = request.POST.get('assign_course_id', '').strip()
        if course_id:
            course = Course.objects.filter(id=course_id).first()
            teacher_id = request.POST.get(f'teacher_id_{course_id}', '').strip()
            attendance_start_time = request.POST.get(f'attendance_start_time_{course_id}', '').strip() or None
            attendance_end_time = request.POST.get(f'attendance_end_time_{course_id}', '').strip() or None
            semester_start_date = request.POST.get(f'semester_start_date_{course_id}', '').strip() or None
            semester_end_date = request.POST.get(f'semester_end_date_{course_id}', '').strip() or None
            teacher = Teacher.objects.filter(id=teacher_id).first() if teacher_id else None
            if course:
                course.teacher = teacher
                course.attendance_start_time = attendance_start_time
                course.attendance_end_time = attendance_end_time
                course.semester_start_date = semester_start_date
                course.semester_end_date = semester_end_date
                course.save(update_fields=['teacher', 'attendance_start_time', 'attendance_end_time', 'semester_start_date', 'semester_end_date'])
                messages.success(request, f'Teacher assignment updated for {course.code}.')
                return redirect('manage_courses')

        code = request.POST.get('code', '').strip().upper()
        title = request.POST.get('title', '').strip()
        department = request.POST.get('department', '').strip()
        section = request.POST.get('section', '').strip()
        teacher_id = request.POST.get('teacher_id', '').strip()
        attendance_start_time = request.POST.get('attendance_start_time', '').strip() or None
        attendance_end_time = request.POST.get('attendance_end_time', '').strip() or None
        semester_start_date = request.POST.get('semester_start_date', '').strip() or None
        semester_end_date = request.POST.get('semester_end_date', '').strip() or None
        teacher = Teacher.objects.filter(id=teacher_id).first() if teacher_id else None
        if code and title and department:
            course, created = Course.objects.get_or_create(code=code, defaults={
                'title': title,
                'department': department,
                'section': section,
                'teacher': teacher,
                'attendance_start_time': attendance_start_time,
                'attendance_end_time': attendance_end_time,
                'semester_start_date': semester_start_date,
                'semester_end_date': semester_end_date,
            })
            if not created:
                course.teacher = teacher
                course.attendance_start_time = attendance_start_time
                course.attendance_end_time = attendance_end_time
                course.semester_start_date = semester_start_date
                course.semester_end_date = semester_end_date
                course.save(update_fields=['teacher', 'attendance_start_time', 'attendance_end_time', 'semester_start_date', 'semester_end_date'])
            if created:
                CourseAudit.objects.create(
                        course_code=course.code,
                        course_title=course.title,
                        department=course.department,
                        section=course.section,
                        action='created',
                        performed_by=request.user.username if request.user.is_authenticated else '',
                        details=json.dumps({'created': True}),
                    )
            messages.success(request, 'Course saved successfully.')
            return redirect('manage_courses')
        messages.error(request, 'Please fill in the course code, title, and department.')

    context = {'courses': courses, 'teachers': teachers}
    return render(request, 'manage_courses.html', context)


@login_required
def edit_course(request, course_id):
    if not request.user.has_perm('accounts.change_course'):
        return redirect('unauthorized')
    course = Course.objects.filter(id=course_id).first()
    if not course:
        messages.error(request, 'Course not found.')
        return redirect('manage_courses')

    if request.method == 'POST':
        code = request.POST.get('code', '').strip().upper()
        title = request.POST.get('title', '').strip()
        department = request.POST.get('department', '').strip()
        section = request.POST.get('section', '').strip()
        teacher_id = request.POST.get('teacher_id', '').strip()
        teacher = Teacher.objects.filter(id=teacher_id).first() if teacher_id else None
        errors = []
        import re
        if not code:
            errors.append('Course code is required.')
        else:
            # allow letters, numbers, hyphen, underscore
            if not re.match(r'^[A-Z0-9_-]+$', code):
                errors.append('Course code may only contain letters, numbers, hyphen and underscore.')
            if len(code) > 20:
                errors.append('Course code must be 20 characters or fewer.')

        if not title:
            errors.append('Course title is required.')
        elif len(title) > 200:
            errors.append('Course title must be 200 characters or fewer.')

        if not department:
            errors.append('Department is required.')
        elif len(department) > 100:
            errors.append('Department must be 100 characters or fewer.')

        # ensure unique code (allow same if it's the same course)
        existing = Course.objects.filter(code=code).exclude(id=course.id).first()
        if existing:
            errors.append('Course code already exists.')

        if errors:
            # If this was an AJAX request, return JSON errors
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'success': False, 'errors': errors}, status=400)
            for e in errors:
                messages.error(request, e)
            return redirect('manage_courses')

        old_snapshot = {
            'code': course.code,
            'title': course.title,
            'department': course.department,
            'section': course.section,
        }

        course.code = code
        course.title = title
        course.department = department
        course.section = section
        course.teacher = teacher
        course.save()

        new_snapshot = {
            'code': course.code,
            'title': course.title,
            'department': course.department,
            'section': course.section,
        }

        CourseAudit.objects.create(
            course_code=course.code,
            course_title=course.title,
            department=course.department,
            section=course.section,
            action='updated',
            performed_by=request.user.username if request.user.is_authenticated else '',
            details=json.dumps({'from': old_snapshot, 'to': new_snapshot}),
        )

        # If AJAX (from modal), return JSON with updated row info
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            edit_url = dj_reverse('edit_course', args=[course.id])
            delete_url = dj_reverse('delete_course', args=[course.id])
            action_html = (
                f'<button type="button" class="btn btn-sm btn-primary btn-edit" '
                f'data-url="{edit_url}" data-code="{course.code}" data-title="{course.title}" '
                f'data-department="{course.department}" data-section="{course.section or ""}">Edit</button> '
            )
            action_html += f'<button type="button" class="btn btn-sm btn-danger btn-delete" data-url="{delete_url}" data-code="{course.code}" data-title="{course.title}">Delete</button>'
            return JsonResponse({
                'success': True,
                'message': 'Course updated successfully.',
                'course': {
                    'id': course.id,
                    'code': course.code,
                    'title': course.title,
                    'department': course.department,
                    'section': course.section or '',
                    'action_html': action_html,
                }
            })

        messages.success(request, 'Course updated successfully.')
        return redirect('manage_courses')

    return render(request, 'edit_course.html', {'course': course, 'teachers': Teacher.objects.all().order_by('full_name')})


@login_required
def delete_course(request, course_id):
    if not request.user.has_perm('accounts.delete_course'):
        return redirect('unauthorized')
    course = Course.objects.filter(id=course_id).first()
    if not course:
        messages.error(request, 'Course not found.')
        return redirect('manage_courses')

    if request.method == 'POST':
        snapshot = {
            'code': course.code,
            'title': course.title,
            'department': course.department,
            'section': course.section,
        }
        course.delete()
        CourseAudit.objects.create(
            course_code=snapshot.get('code', ''),
            course_title=snapshot.get('title', ''),
            department=snapshot.get('department', ''),
            section=snapshot.get('section', ''),
            action='deleted',
            performed_by=request.user.username if request.user.is_authenticated else '',
            details=json.dumps({'deleted': snapshot}),
        )
        messages.success(request, 'Course deleted successfully.')
        return redirect('manage_courses')

    return render(request, 'delete_course.html', {'course': course})


@admin_required
def manage_course_permissions(request):
    # UI to assign course-related permissions to groups
    # permissions: add_course, change_course, delete_course, view_course
    course_ct = ContentType.objects.get_for_model(Course)
    perms = Permission.objects.filter(content_type=course_ct).filter(codename__in=['add_course','change_course','delete_course','view_course'])
    groups = Group.objects.all().order_by('name')

    if request.method == 'POST':
        group_id = request.POST.get('group_id')
        selected = request.POST.getlist('perms')
        group = Group.objects.filter(id=group_id).first()
        if group:
            # clear existing course perms and set new ones
            for p in perms:
                if p.codename in selected:
                    group.permissions.add(p)
                else:
                    group.permissions.remove(p)
            messages.success(request, f'Permissions updated for group {group.name}.')
            return redirect('manage_course_permissions')

    context = {
        'perms': perms,
        'groups': groups,
    }
    return render(request, 'manage_permissions.html', context)


@login_required
def export_courses_csv(request):
    if not request.user.has_perm('accounts.view_course'):
        return redirect('unauthorized')
    qs = Course.objects.all().order_by('code')
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(['code', 'title', 'department', 'section'])
    for c in qs:
        writer.writerow([c.code, c.title, c.department, c.section or ''])
    resp = HttpResponse(buffer.getvalue(), content_type='text/csv')
    resp['Content-Disposition'] = 'attachment; filename=courses.csv'
    return resp


@login_required
def import_courses_csv(request):
    if not request.user.has_perm('accounts.add_course') and not request.user.has_perm('accounts.change_course'):
        return redirect('unauthorized')
    if request.method == 'POST':
        # Support confirmed import via posted CSV text (from preview step)
        csv_text = request.POST.get('csv_text')
        if csv_text:
            text = csv_text
        else:
            f = request.FILES.get('csv_file')
            if not f:
                messages.error(request, 'Please upload a CSV file.')
                return redirect('manage_courses')
            try:
                text = f.read().decode('utf-8')
            except Exception:
                messages.error(request, 'Unable to read uploaded file. Ensure it is UTF-8 encoded CSV.')
                return redirect('manage_courses')

        # If CSV is large, run background import and provide a status URL
        THRESHOLD = 5000
        if len(text) > THRESHOLD:
            job_id = str(uuid.uuid4())
            # initialize cache key for job
            cache_key = f'course_import:{job_id}'
            cache.set(cache_key, {'status': 'queued', 'total': 0, 'processed': 0, 'created': 0, 'updated': 0, 'errors': [], 'message': ''}, None)
            # dispatch Celery task
            try:
                tasks.process_courses_csv.delay(job_id, text, request.user.username)
            except Exception:
                # fallback to thread-based processing if Celery isn't available
                with IMPORT_JOBS_LOCK:
                    IMPORT_JOBS[job_id] = {'status': 'queued', 'total': 0, 'processed': 0, 'created': 0, 'updated': 0, 'errors': [], 'message': ''}
                def run_import(job_id, csv_text, user_name):
                    with IMPORT_JOBS_LOCK:
                        IMPORT_JOBS[job_id]['status'] = 'running'
                    reader = csv.DictReader(io.StringIO(csv_text))
                    rows = list(reader)
                    total = len(rows)
                    with IMPORT_JOBS_LOCK:
                        IMPORT_JOBS[job_id]['total'] = total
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
                            with IMPORT_JOBS_LOCK:
                                IMPORT_JOBS[job_id]['processed'] = i
                                IMPORT_JOBS[job_id]['created'] = created
                                IMPORT_JOBS[job_id]['updated'] = updated
                                IMPORT_JOBS[job_id]['errors'] = errors[:50]
                    with IMPORT_JOBS_LOCK:
                        IMPORT_JOBS[job_id]['status'] = 'completed'
                        IMPORT_JOBS[job_id]['message'] = f'Imported: {created} created, {updated} updated.'
                t = threading.Thread(target=run_import, args=(job_id, text, request.user.username), daemon=True)
                t.start()

            return redirect('import_status', job_id=job_id)

        # small CSV: process synchronously
        reader = csv.DictReader(io.StringIO(text))
        created = 0
        updated = 0
        errors = []
        for i, row in enumerate(reader, start=1):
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
                CourseAudit.objects.create(course_code=course.code, course_title=course.title, department=course.department, section=course.section, action='updated', performed_by=request.user.username, details=json.dumps({'from': old, 'to': new}))
                updated += 1
            else:
                course = Course.objects.create(code=code, title=title, department=department, section=section)
                CourseAudit.objects.create(course_code=course.code, course_title=course.title, department=course.department, section=course.section, action='created', performed_by=request.user.username, details=json.dumps({'created': True}))
                created += 1

        msg = f'Imported: {created} created, {updated} updated.'
        if errors:
            msg += ' Some rows had errors.'
            for e in errors[:5]:
                messages.error(request, e)
        messages.success(request, msg)
        return redirect('manage_courses')
    return redirect('manage_courses')


@login_required
def import_courses_preview(request):
    if not request.user.has_perm('accounts.add_course') and not request.user.has_perm('accounts.change_course'):
        return redirect('unauthorized')
    if request.method != 'POST':
        return redirect('manage_courses')
    f = request.FILES.get('csv_file')
    if not f:
        messages.error(request, 'Please upload a CSV file for preview.')
        return redirect('manage_courses')
    try:
        text = f.read().decode('utf-8')
    except Exception:
        messages.error(request, 'Unable to read uploaded file. Ensure it is UTF-8 encoded CSV.')
        return redirect('manage_courses')

    reader = csv.DictReader(io.StringIO(text))
    rows = []
    errors = []
    for i, row in enumerate(reader, start=1):
        code = (row.get('code') or '').strip().upper()
        title = (row.get('title') or '').strip()
        department = (row.get('department') or '').strip()
        section = (row.get('section') or '').strip()
        row_errs = []
        if not code:
            row_errs.append('code required')
        elif len(code) > 20:
            row_errs.append('code too long')
        if not title:
            row_errs.append('title required')
        if not department:
            row_errs.append('department required')
        rows.append({'line': i, 'code': code, 'title': title, 'department': department, 'section': section, 'errors': row_errs})
        if row_errs:
            errors.append((i, row_errs))

    context = {
        'rows': rows,
        'errors': errors,
        'csv_text': text,
    }
    return render(request, 'import_preview.html', context)


@login_required
def import_status(request, job_id):
    # HTML status page
    with IMPORT_JOBS_LOCK:
        job = IMPORT_JOBS.get(job_id)
    if not job:
        return render(request, 'import_status.html', {'error': 'Job not found.'})
    return render(request, 'import_status.html', {'job_id': job_id})


@login_required
def import_status_api(request, job_id):
    # JSON status for polling - prefer cache (Redis) then fallback to in-memory
    cache_key = f'course_import:{job_id}'
    job = cache.get(cache_key)
    if job is not None:
        return JsonResponse(job)
    with IMPORT_JOBS_LOCK:
        job = IMPORT_JOBS.get(job_id)
    if not job:
        return JsonResponse({'error': 'not found'}, status=404)
    return JsonResponse(job)


@admin_required
def group_course_permissions(request, group_id):
    # Return JSON list of course-related permission codenames for the group
    group = Group.objects.filter(id=group_id).first()
    if not group:
        return JsonResponse({'error': 'not found'}, status=404)
    course_ct = ContentType.objects.get_for_model(Course)
    perms_qs = Permission.objects.filter(content_type=course_ct).filter(codename__in=['add_course','change_course','delete_course','view_course'])
    group_perms = set(p.codename for p in group.permissions.filter(id__in=[p.id for p in perms_qs]))
    return JsonResponse({'perms': list(group_perms)})


@login_required
def course_list_api(request):
    # Server-side endpoint for DataTables: supports search, ordering, pagination
    # require view permission
    if not request.user.has_perm('accounts.view_course'):
        return JsonResponse({'error': 'forbidden'}, status=403)
    qs = Course.objects.all()
    total_count = qs.count()

    # DataTables params
    draw = int(request.GET.get('draw', '1'))
    start = int(request.GET.get('start', '0'))
    length = int(request.GET.get('length', '10'))
    search_value = request.GET.get('search[value]', '').strip()

    if search_value:
        qs = qs.filter(
            models.Q(code__icontains=search_value) |
            models.Q(title__icontains=search_value) |
            models.Q(department__icontains=search_value) |
            models.Q(section__icontains=search_value)
        )

    records_filtered = qs.count()

    # ordering
    order_col = request.GET.get('order[0][column]')
    order_dir = request.GET.get('order[0][dir]', 'asc')
    columns = ['code', 'title', 'department', 'section']
    if order_col and order_col.isdigit():
        idx = int(order_col)
        if 0 <= idx < len(columns):
            colname = columns[idx]
            if order_dir == 'desc':
                qs = qs.order_by('-' + colname)
            else:
                qs = qs.order_by(colname)

    # pagination
    end = start + length
    items = list(qs[start:end])

    data = []
    for c in items:
        edit_url = dj_reverse('edit_course', args=[c.id])
        delete_url = dj_reverse('delete_course', args=[c.id])
        action_parts = []
        if request.user.has_perm('accounts.change_course'):
            action_parts.append(
                f'<a href="{edit_url}" class="btn btn-sm btn-primary btn-edit" '
                f'data-url="{edit_url}" data-code="{c.code}" data-title="{c.title}" '
                f'data-department="{c.department}" data-section="{c.section or ""}">Edit</a>'
            )
        if request.user.has_perm('accounts.delete_course'):
            action_parts.append(f'<a href="{delete_url}" class="btn btn-sm btn-danger btn-delete" data-url="{delete_url}" data-code="{c.code}" data-title="{c.title}">Delete</a>')
        action_html = ' '.join(action_parts)
        data.append([c.code, c.title, c.department, c.section or '', action_html])

    return JsonResponse({
        'draw': draw,
        'recordsTotal': total_count,
        'recordsFiltered': records_filtered,
        'data': data,
    })


@login_required
def enroll_student(request, student_id=None):
    students = Student.objects.all().order_by('full_name')
    selected_student = None
    if student_id:
        selected_student = get_object_or_404(Student, id=student_id)
    elif request.method == "POST":
        sid = request.POST.get("student_id")
        selected_student = get_object_or_404(Student, id=sid)

    courses = Course.objects.all().order_by('code')

    if request.method == "POST":
        course_ids = request.POST.getlist('course_ids')
        if selected_student:
            active_period = get_active_academic_period(selected_student)
            selected_student.semester = active_period.semester
            selected_student.term = active_period.term
            selected_student.save(update_fields=['semester', 'term'])
            selected_student.courses.set(course_ids)
            AcademicEnrollment.objects.filter(student=selected_student, academic_period=active_period).update(is_active=False)
            AcademicEnrollment.objects.bulk_create(
                [AcademicEnrollment(student=selected_student, course_id=course_id, academic_period=active_period) for course_id in course_ids],
                ignore_conflicts=True,
            )
            AcademicEnrollment.objects.filter(student=selected_student, academic_period=active_period, course_id__in=course_ids).update(is_active=True)
            messages.success(request, f"{selected_student.full_name} enrolled successfully.")
            return redirect('enroll_student_for_student', student_id=selected_student.id)

    context = {
        "students": students,
        "student": selected_student,
        "courses": courses,
        "active_period": get_active_academic_period(selected_student),
    }
    return render(request, "enroll_students.html", context)


@admin_required
def add_student(request):
    if request.method == "POST":
        student_id = request.POST.get("student_id", "").strip()
        full_name = request.POST.get("full_name", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        date_of_birth = request.POST.get("date_of_birth", "").strip()
        department = request.POST.get("department", "").strip()
        semester = request.POST.get("semester", "").strip()
        term = request.POST.get("term", "fall").strip().lower()
        admission_date = request.POST.get("admission_date", "").strip()

        context = {
            "student_id": student_id,
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "date_of_birth": date_of_birth,
            "department": department,
            "semester": semester,
            "term": term,
            "admission_date": admission_date,
            "phone_error": None,
            "error_message": None,
        }

        if not student_id or not full_name or not email or not phone or not department or not semester or not admission_date or not date_of_birth:
            context["error_message"] = "Please fill in all required fields."
            return render(request, "add_student.html", context)

        if not is_valid_email_address(email):
            context["error_message"] = "Please enter a valid email address."
            return render(request, "add_student.html", context)

        if not phone.isdigit():
            context["phone_error"] = "Phone number must contain only digits."
            return render(request, "add_student.html", context)

        if len(phone) < 11:
            context["phone_error"] = "Phone number must be at least 11 digits."
            return render(request, "add_student.html", context)

        Student.objects.create(
            student_id=student_id,
            full_name=full_name,
            email=email,
            phone=phone,
            date_of_birth=date_of_birth,
            department=department,
            semester=semester,
            term=term if term in dict(Student.TERM_CHOICES) else 'fall',
            admission_date=admission_date,
        )
        messages.success(request, "Student added successfully.")
        return redirect("home")

    return render(request, "add_student.html")


@admin_required
def edit_student(request, id):
    student = Student.objects.get(id=id)

    if request.method == "POST":
        student.student_id = request.POST.get("student_id", "").strip()
        student.full_name = request.POST.get("full_name", "").strip()
        student.email = request.POST.get("email", "").strip()
        student.phone = request.POST.get("phone", "").strip()
        student.department = request.POST.get("department", "").strip()
        student.semester = request.POST.get("semester", "").strip()
        student.term = request.POST.get("term", "fall").strip().lower()

        context = {"student": student, "phone_error": None, "error_message": None}

        if not student.student_id or not student.full_name or not student.email or not student.phone or not student.department or not student.semester or student.term not in dict(Student.TERM_CHOICES):
            context["error_message"] = "Please fill in all required fields."
            return render(request, "edit_student.html", context)

        if not is_valid_email_address(student.email):
            context["error_message"] = "Please enter a valid email address."
            return render(request, "edit_student.html", context)

        if not student.phone.isdigit():
            context["phone_error"] = "Phone number must contain only digits."
            return render(request, "edit_student.html", context)

        if len(student.phone) < 11:
            context["phone_error"] = "Phone number must be at least 11 digits."
            return render(request, "edit_student.html", context)

        student.save()
        messages.success(request, "Student updated successfully.")
        return redirect("home")

    context = {"student": student}
    return render(request, "edit_student.html", context)


@admin_required
def delete_student(request, id):
    student = Student.objects.get(id=id)

    if request.method == "POST":
        student.delete()
        messages.success(request, "Student deleted successfully.")
        return redirect("home")

    context = {"student": student}
    return render(request, "delete_student.html", context)

def student_verify(request):

    if request.method == "POST":

        student_id = request.POST.get("student_id","").strip()
        full_name = request.POST.get("full_name","").strip()


        student = Student.objects.filter(
            student_id=student_id,
            full_name__iexact=full_name
        ).first()


        if student:

            request.session["verified_student_id"] = student.id

            messages.success(
                request,
                f"Welcome {student.full_name}"
            )

            return redirect("home")

        else:

            messages.error(
                request,
                "Student ID and Name do not match."
            )


    return render(
        request,
        "student_verify.html"
    )



def _payment_student(request):
    if request.user.is_staff or request.user.is_superuser:
        return None
    verified_id = request.session.get('verified_student_id')
    return Student.objects.filter(id=verified_id).first() if verified_id else Student.objects.filter(email__iexact=request.user.email).first()


def _sslcommerz_url(kind):
    base = 'https://sandbox.sslcommerz.com' if settings.SSLCOMMERZ_IS_SANDBOX else 'https://securepay.sslcommerz.com'
    if kind == 'validate':
        return f'{base}/validator/api/validationserverAPI.php'
    return f'{base}/gwprocess/v4/api.php'


def _gateway_json(url, data):
    request = UrlRequest(url, data=urlencode(data).encode('utf-8'), method='POST')
    with urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode('utf-8'))


@login_required
def student_payment(request):
    student = _payment_student(request)
    if not student:
        return redirect('unauthorized')

    if request.method == 'POST':
        try:
            amount = Decimal(request.POST.get('amount', '').strip()).quantize(Decimal('0.01'))
        except (InvalidOperation, AttributeError):
            amount = Decimal('0')
        if amount < Decimal('10.00'):
            messages.error(request, 'Enter a valid payment amount of at least BDT 10.00.')
            return redirect('student_payment')
        customer_phone = request.POST.get('customer_phone', '').strip()
        payment_method = request.POST.get('payment_method', 'card').strip()[:40]
        phone_digits = ''.join(character for character in customer_phone if character.isdigit())
        if len(phone_digits) < 10 or len(phone_digits) > 15:
            messages.error(request, 'Enter a valid mobile number for payment verification.')
            return redirect('student_payment')
        if not settings.SSLCOMMERZ_STORE_ID or not settings.SSLCOMMERZ_STORE_PASSWORD:
            messages.error(request, 'SSLCommerz is not configured yet. Add sandbox credentials to the environment first.')
            return redirect('student_payment')

        transaction_id = f'EDU-{student.student_id}-{uuid.uuid4().hex[:16].upper()}'
        payment = Payment.objects.create(student=student, amount=amount, customer_phone=customer_phone, payment_method=payment_method, transaction_id=transaction_id, status='pending')
        if settings.SSLCOMMERZ_DEMO_OTP and payment_method == 'mobile':
            request.session['demo_payment_id'] = payment.id
            request.session['demo_payment_otp'] = '123456'
            request.session['demo_payment_phone'] = customer_phone
            return redirect('student_payment_verify')
        callback_base = request.build_absolute_uri('/')[:-1]
        payload = {
            'store_id': settings.SSLCOMMERZ_STORE_ID,
            'store_passwd': settings.SSLCOMMERZ_STORE_PASSWORD,
            'total_amount': str(amount),
            'currency': 'BDT',
            'tran_id': transaction_id,
            'success_url': settings.SSLCOMMERZ_SUCCESS_URL or f'{callback_base}{dj_reverse("payment_success")}',
            'fail_url': settings.SSLCOMMERZ_FAIL_URL or f'{callback_base}{dj_reverse("payment_fail")}',
            'cancel_url': settings.SSLCOMMERZ_CANCEL_URL or f'{callback_base}{dj_reverse("payment_cancel")}',
            'ipn_url': settings.SSLCOMMERZ_IPN_URL or f'{callback_base}{dj_reverse("payment_ipn")}',
            'cus_name': student.full_name,
            'cus_email': student.email,
            'cus_phone': customer_phone,
            'product_name': 'Student fee payment',
            'product_category': 'Education',
            'product_profile': 'general',
            'shipping_method': 'NO',
            'num_of_item': 1,
            'value_a': student.student_id,
        }
        try:
            result = _gateway_json(_sslcommerz_url('init'), payload)
        except Exception:
            payment.status = 'failed'
            payment.save(update_fields=['status', 'updated_at'])
            messages.error(request, 'SSLCommerz could not be reached. Please try again.')
            return redirect('student_payment')
        payment.gateway_response = result
        payment.save(update_fields=['gateway_response', 'updated_at'])
        gateway_url = result.get('GatewayPageURL')
        if not gateway_url:
            payment.status = 'failed'
            payment.save(update_fields=['status', 'updated_at'])
            messages.error(request, result.get('failedreason') or 'Payment session could not be created.')
            return redirect('student_payment')
        return render(request, 'payment_redirect.html', {'gateway_url': gateway_url})

    return render(request, 'student_payment.html', {
        'student': student,
        'customer_phone': student.phone,
        'payments': student.payments.all()[:10],
        'sandbox': settings.SSLCOMMERZ_IS_SANDBOX,
        'demo_otp': settings.SSLCOMMERZ_DEMO_OTP,
    })


@login_required
def student_payment_verify(request):
    student = _payment_student(request)
    payment = Payment.objects.filter(id=request.session.get('demo_payment_id'), student=student, status='pending').first() if student else None
    if not payment:
        return redirect('student_payment')
    if request.method == 'POST':
        if request.POST.get('otp', '').strip() != request.session.get('demo_payment_otp'):
            messages.error(request, 'Invalid demo OTP. Use the OTP shown on this page.')
            return redirect('student_payment_verify')
        payment.status = 'paid'
        payment.gateway_transaction_id = f'DEMO-{payment.transaction_id}'
        payment.gateway_validation_id = 'DEMO-VALIDATED'
        payment.gateway_response = {'mode': 'demo_otp', 'phone': payment.customer_phone}
        payment.save(update_fields=['status', 'gateway_transaction_id', 'gateway_validation_id', 'gateway_response', 'updated_at'])
        request.session['last_payment_id'] = payment.id
        for key in ('demo_payment_id', 'demo_payment_otp', 'demo_payment_phone'):
            request.session.pop(key, None)
        return redirect('student_payment_processing')
    return render(request, 'student_payment_verify.html', {
        'student': student,
        'payment': payment,
        'phone': request.session.get('demo_payment_phone', payment.customer_phone),
        'demo_otp': request.session.get('demo_payment_otp'),
    })


@login_required
def student_payment_processing(request):
    student = _payment_student(request)
    payment = Payment.objects.filter(id=request.session.get('last_payment_id'), student=student).first() if student else None
    if not payment:
        return redirect('student_payment')
    return render(request, 'student_payment_processing.html', {'payment': payment})


def _payment_callback(request, status):
    transaction_id = request.POST.get('tran_id') or request.GET.get('tran_id')
    payment = Payment.objects.filter(transaction_id=transaction_id).first()
    if not payment:
        return redirect('student_payment')
    payment.gateway_transaction_id = request.POST.get('bank_tran_id', '') or request.GET.get('bank_tran_id', '')
    payment.payment_method = request.POST.get('card_type', '') or request.GET.get('card_type', '')
    payment.gateway_response = dict(request.POST.items()) or dict(request.GET.items())
    validation_id = request.POST.get('val_id', '') or request.GET.get('val_id', '')
    if status == 'paid':
        if not validation_id or not settings.SSLCOMMERZ_STORE_ID or not settings.SSLCOMMERZ_STORE_PASSWORD:
            status = 'failed'
        else:
            try:
                validation = _gateway_json(_sslcommerz_url('validate'), {
                    'val_id': validation_id,
                    'store_id': settings.SSLCOMMERZ_STORE_ID,
                    'store_passwd': settings.SSLCOMMERZ_STORE_PASSWORD,
                    'format': 'json',
                })
                valid = validation.get('status') == 'VALID'
                same_transaction = validation.get('tran_id') == payment.transaction_id
                same_amount = Decimal(str(validation.get('amount', '0'))) == payment.amount
                if not (valid and same_transaction and same_amount):
                    status = 'failed'
                payment.gateway_response['validation'] = validation
            except Exception:
                status = 'failed'
        payment.gateway_validation_id = validation_id
    payment.status = status
    payment.save(update_fields=['gateway_transaction_id', 'payment_method', 'gateway_validation_id', 'gateway_response', 'status', 'updated_at'])
    return redirect('student_payment')


@csrf_exempt
def payment_success(request):
    return _payment_callback(request, 'paid')


@csrf_exempt
def payment_fail(request):
    return _payment_callback(request, 'failed')


@csrf_exempt
def payment_cancel(request):
    return _payment_callback(request, 'cancelled')


@csrf_exempt
def payment_ipn(request):
    _payment_callback(request, 'paid')
    return HttpResponse('OK')


def student_portal(request):

    student_id = request.session.get(
        "verified_student_id"
    )


    if not student_id:

        return redirect(
            "student_verify"
        )


    student = get_object_or_404(
        Student,
        id=student_id
    )


    courses = student.courses.all()


    submissions = student.submissions.all()


    results = student.course_results.all()


    attendance = student.attendance_records.all()


    context={

        "student":student,

        "courses":courses,

        "submissions":submissions,

        "results":results,

        "attendance":attendance,

    }


    return render(
        request,
        "student_portal.html",context
    )


@login_required
def active_attendance_sessions_api(request):
    # returns JSON list of active sessions relevant to the logged-in user
    from .models import AttendanceSession
    user = request.user
    if user.is_staff:
        teacher = Teacher.objects.filter(email=user.email).first()
        qs = AttendanceSession.objects.filter(teacher=teacher, is_active=True) if teacher else AttendanceSession.objects.none()
    else:
        student = Student.objects.filter(email=user.email).first()
        if not student:
            return JsonResponse([], safe=False)
        qs = AttendanceSession.objects.filter(course__in=student.courses.all(), is_active=True)

    data = [
        {
            'session_id': s.session_id,
            'course': s.course.code,
            'course_title': s.course.title,
            'start_time': s.start_time.isoformat(),
        }
        for s in qs.select_related('course')
    ]
    return JsonResponse(data, safe=False)


@login_required
def start_scheduled_attendance(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)

    student = Student.objects.filter(email=request.user.email).first()
    verified_id = request.session.get('verified_student_id')
    if verified_id:
        student = Student.objects.filter(id=verified_id).first() or student
    if not student:
        return JsonResponse({'status': 'error', 'message': 'Student profile not found'}, status=404)

    course = student.courses.filter(id=request.POST.get('course_id')).select_related('teacher').first()
    if not course or not course.teacher:
        return JsonResponse({'status': 'error', 'message': 'Select an enrolled course with an assigned teacher.'}, status=400)
    requested_session_id = request.POST.get('session_id', '').strip()
    if requested_session_id:
        scheduled_session = AttendanceSession.objects.filter(
            course=course,
            session_id=requested_session_id,
            scheduled_start__isnull=False,
            scheduled_end__isnull=False,
        ).first()
        if not scheduled_session:
            return JsonResponse({'status': 'error', 'message': 'The selected attendance session was not found.'}, status=404)
    else:
        scheduled_session = AttendanceSession.objects.filter(
            course=course,
            scheduled_start__isnull=False,
            scheduled_end__isnull=False,
        ).order_by('-scheduled_start').first()
    if scheduled_session:
        if not scheduled_session.attendance_is_open:
            return JsonResponse({'status': 'error', 'message': 'Attendance is outside the scheduled class window.'}, status=400)
        session = scheduled_session
    else:
        if not course.attendance_start_time or not course.attendance_end_time:
            return JsonResponse({'status': 'error', 'message': 'No attendance time has been configured for this course.'}, status=400)
        current_time = timezone.localtime().time()
        if not (course.attendance_start_time <= current_time <= course.attendance_end_time):
            return JsonResponse({
                'status': 'error',
                'message': f'Attendance is available from {course.attendance_start_time.strftime("%H:%M")} to {course.attendance_end_time.strftime("%H:%M")}.',
            }, status=400)
        session = AttendanceSession.objects.create(
            session_id=str(uuid.uuid4()),
            course=course,
            teacher=course.teacher,
            is_active=True,
        )
        _initialize_attendance_session_records(session)
    return JsonResponse({'status': 'success', 'session_id': session.session_id, 'course': course.code})


@login_required
def project_chatbot(request):
    if request.method not in ('GET', 'POST'):
        return JsonResponse({'error': 'GET or POST required'}, status=405)
    question = request.GET.get('q', '') if request.method == 'GET' else request.POST.get('q', '')
    if len(question) > 500:
        return JsonResponse({'error': 'Please keep questions under 500 characters.'}, status=400)
    try:
        verified_student_id = request.session.get('verified_student_id')
        chatbot_student = Student.objects.filter(id=verified_student_id).first() if verified_student_id else None
        answer = answer_project_question(request.user, question, student=chatbot_student)
    except Exception:
        return JsonResponse({'error': 'The assistant could not complete that search.'}, status=503)
    return JsonResponse({'answer': answer, 'question': question})

def reports(request):
    return render(request, 'reports.html')