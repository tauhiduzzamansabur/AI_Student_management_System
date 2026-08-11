from functools import wraps
import json
import csv
import io
import threading
import uuid

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse as dj_reverse
from django.utils.dateparse import parse_date
from django.db import models
from django.shortcuts import render
from .models import AssignmentGrade, Student
from django.contrib import messages
from django.shortcuts import get_object_or_404
from django.shortcuts import render
from .models import Student


from .models import (
    Assignment,
    AssignmentGrade,
    AssignmentMark,
    AttendanceRecord,
    Course,
    CourseResult,
    ExamResult,
    Student,
    Submission,
    Teacher,
    CourseAudit
)
from .student import get_student_dashboard_context
from .teacher import get_teacher_dashboard_context
from . import tasks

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
            records = student.attendance_records.all()
            if records.exists():
                present_count = records.filter(present=True).count()
                total_count = records.count()
                attendance_percentage = round((present_count / total_count) * 100, 1) if total_count else 0
                latest_record = records.order_by('-date').first()
                if latest_record:
                    attendance_summary.append({
                        'student_name': student.full_name,
                        'course_name': latest_record.course.title,
                        'attendance_percentage': attendance_percentage,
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
    student_profile = get_object_or_404 (Student, id=student_profile_id)

    context = get_student_dashboard_context(student_profile)
    context["student"] = student_profile
    return render(request,"student_home.html",context)


def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    if request.method == "POST":
        username = request.POST.get("username", "")
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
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
        'error_message': None,
    }

    if request.method == 'POST':
        student_id = request.POST.get('student_id', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        phone = request.POST.get('phone', '').strip()
        date_of_birth = request.POST.get('date_of_birth', '').strip()
        department = request.POST.get('department', '').strip()
        semester = request.POST.get('semester', '').strip()
        admission_date = request.POST.get('admission_date', '').strip()

        if not student_id or not full_name or not phone or not date_of_birth or not department or not semester or not admission_date:
            context['error_message'] = 'Please complete all required student profile fields.'
            return render(request, 'student_profile_setup.html', context)

        Student.objects.create(
            student_id=student_id,
            full_name=full_name,
            email=request.user.email,
            phone=phone,
            date_of_birth=date_of_birth,
            department=department,
            semester=semester,
            admission_date=admission_date,
        )
        messages.success(request, 'Student profile created successfully.')
        return redirect('home')

    return render(request, 'student_profile_setup.html', context)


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

        messages.success(request, "Registration successful. You can now log in.")
        return redirect("login")

    return render(request, "register.html")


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
            messages.success(request, 'Attendance saved successfully.')
            return redirect('teacher_attendance')

    context = {
        'teacher': teacher_profile,
        'courses': courses,
        'selected_course': selected_course,
        'students': students,
        'selected_section': selected_section,
        'sections': sections,
    }
    return render(request, 'teacher_attendance.html', context)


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
            semester = request.POST.get('semester', '').strip()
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
                    semester=int(semester) if semester else 1,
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
    }
    return render(request, 'teacher_results.html', context)


@login_required
def teacher_assignments(request):
    teacher_profile = Teacher.objects.filter(email=request.user.email).first()
    if not teacher_profile:
        return redirect('teacher_profile_setup')

    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    selected_course = None
    students = []
    selected_section = ''
    sections = []
    assignments = []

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
            assignments = list(selected_course.assignments.all())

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
    }
    return render(request, 'teacher_assignments.html', context)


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
                    exam_type=exam_type,
                    defaults={
                        'marks_obtained': obtained,
                        'total_marks': total,
                        'grade_letter': grade,
                        'remarks': remark,
                        'teacher': teacher_profile,
                    },
                )
            messages.success(request, 'Exam results saved successfully.')
            return redirect('teacher_exams')

    context = {
        'teacher': teacher_profile,
        'courses': courses,
        'selected_course': selected_course,
        'students': students,
        'selected_section': selected_section,
        'sections': sections,
    }
    return render(request, 'teacher_exams.html', context)


@login_required
def student_academic_report(request):
    student_id = request.session.get("verified_student_id")
    if not student_id:
        return redirect("student_verify")

    student_profile = get_object_or_404(Student, id=student_id)
    if not student_profile:
        return redirect('student_profile_setup')

    attendance_records = AttendanceRecord.objects.filter(student=student_profile).select_related('course')
    course_results = CourseResult.objects.filter(student=student_profile).select_related('course')
    assignment_grades = AssignmentGrade.objects.filter(student=student_profile).select_related('course')
    submissions = Submission.objects.filter(student=student_profile).select_related('course')
    exam_results = ExamResult.objects.filter(student=student_profile).select_related('course')

    context = {
        'student': student_profile,
        'attendance_records': attendance_records,
        'course_results': course_results,
        'assignment_grades': assignment_grades,
        'submissions': submissions,
        'exam_results': exam_results,
        'cgpa': round(sum(result.percentage for result in course_results) / len(course_results), 2) if course_results else 0,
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

    courses = student.courses.all()
    submissions = student.submissions.all()
    assignments = Assignment.objects.filter(course__in=courses).order_by('course__code', 'due_date', 'title')

    if request.method == "POST":

        course_id = request.POST.get("course_id")
        submission_type = request.POST.get("submission_type")
        title = request.POST.get("title")
        uploaded_file = request.FILES.get("uploaded_file")
        assignment_id = request.POST.get("assignment_id")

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

        Submission.objects.create(
            student=student,
            course=course,
            assignment=assignment,
            submission_type=submission_type,
            title=title,
            uploaded_file=uploaded_file
        )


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
            teacher = Teacher.objects.filter(id=teacher_id).first() if teacher_id else None
            if course:
                course.teacher = teacher
                course.save(update_fields=['teacher'])
                messages.success(request, f'Teacher assignment updated for {course.code}.')
                return redirect('manage_courses')

        code = request.POST.get('code', '').strip().upper()
        title = request.POST.get('title', '').strip()
        department = request.POST.get('department', '').strip()
        section = request.POST.get('section', '').strip()
        teacher_id = request.POST.get('teacher_id', '').strip()
        teacher = Teacher.objects.filter(id=teacher_id).first() if teacher_id else None
        if code and title and department:
            course, created = Course.objects.get_or_create(code=code, defaults={'title': title, 'department': department, 'section': section, 'teacher': teacher})
            if not created and teacher is not None:
                course.teacher = teacher
                course.save(update_fields=['teacher'])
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
            selected_student.courses.set(course_ids)
            messages.success(request, f"{selected_student.full_name} enrolled successfully.")
            return redirect('enroll_student_for_student', student_id=selected_student.id)

    context = {
        "students": students,
        "student": selected_student,
        "courses": courses,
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
        admission_date = request.POST.get("admission_date", "").strip()

        context = {
            "student_id": student_id,
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "date_of_birth": date_of_birth,
            "department": department,
            "semester": semester,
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

        context = {"student": student, "phone_error": None, "error_message": None}

        if not student.student_id or not student.full_name or not student.email or not student.phone or not student.department or not student.semester:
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

            return redirect(
                "student_portal"
            )

        else:

            messages.error(
                request,
                "Student ID and Name do not match."
            )


    return render(
        request,
        "student_verify.html"
    )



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