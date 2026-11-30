# Student dashboard/report context. Changes here affect student home, portal,
# academic report, attendance summaries, and visible course notifications.
from .ai import get_student_ai_insights
from .grading import refresh_student_course_results
from datetime import date, timedelta
from django.db import models
from django.utils import timezone

from .models import (
    AcademicPeriod,
    AcademicEnrollment,
    Assignment,
    AssignmentGrade,
    AttendanceSession,
    CourseResult,
    Course,
    Exam,
    ExamResult,
    OnlineClass,
    Student,
    TeacherNotification,
)


def get_period_courses(student_profile, period):
    """Return only courses manually enrolled for the selected academic period."""
    enrollments = AcademicEnrollment.objects.filter(
        student=student_profile,
        academic_period=period,
        is_active=True,
    )
    if not enrollments.exists() and not AcademicEnrollment.objects.filter(student=student_profile).exists():
        return student_profile.courses.select_related('teacher').order_by('code')
    enrollment_ids = enrollments.values_list('course_id', flat=True)
    return Course.objects.filter(id__in=enrollment_ids).select_related('teacher').order_by('code')


def get_active_academic_period(student_profile=None):
    active_period = AcademicPeriod.current()
    if active_period:
        if active_period.end_date and active_period.end_date < date.today():
            next_term = 'fall' if active_period.term == 'summer' else 'summer'
            next_year = active_period.academic_year if next_term == 'fall' else active_period.academic_year + 1
            next_period = AcademicPeriod.objects.filter(
                academic_year=next_year,
                semester=active_period.semester,
                term=next_term,
            ).first()
            if not next_period:
                next_period = AcademicPeriod.objects.create(
                    academic_year=next_year,
                    semester=active_period.semester,
                    term=next_term,
                    start_date=active_period.end_date + timedelta(days=1),
                    is_active=True,
                )
            elif not next_period.is_active:
                next_period.is_active = True
                next_period.save(update_fields=['is_active'])
            active_period = next_period
        return active_period

    latest_period = AcademicPeriod.objects.order_by(
        '-academic_year', '-semester', '-id'
    ).first()
    if latest_period:
        return latest_period

    class FallbackPeriod:
        is_fallback = True
        academic_year = timezone.now().year
        semester = student_profile.semester if student_profile else 1
        term = student_profile.term if student_profile else 'fall'

    return FallbackPeriod()


def get_published_course_grades(student_profile, enrolled_courses, period):
    course_results = CourseResult.objects.filter(
        student=student_profile,
        course__in=enrolled_courses,
        academic_year=period.academic_year,
        semester=period.semester,
        term=period.term,
    ).select_related('course')
    exam_results = ExamResult.objects.filter(
        student=student_profile,
        course__in=enrolled_courses,
        academic_year=period.academic_year,
        semester=period.semester,
        term=period.term,
    ).select_related('course')
    if not exam_results.exists() and not course_results.exists():
        # Read legacy records only when the active period has no stored result.
        exam_results = ExamResult.objects.filter(
            student=student_profile,
            course__in=enrolled_courses,
            semester=1,
            term='fall',
        ).select_related('course')
    assignment_grades = AssignmentGrade.objects.filter(
        student=student_profile,
        course__in=enrolled_courses,
    )

    published = {}
    for course in enrolled_courses:
        result = course_results.filter(course=course).first()
        mid_result = exam_results.filter(course=course, exam_type='mid_term').first()
        final_result = exam_results.filter(course=course, exam_type='final_term').first()
        assignments = assignment_grades.filter(course=course)
        attendance = student_profile.attendance_records.filter(course=course)
        required_assignments = Assignment.objects.filter(course=course)
        graded_assignment_names = {item.assignment_name.strip().lower() for item in assignments}
        all_assignments_graded = all(
            assignment.title.strip().lower() in graded_assignment_names
            for assignment in required_assignments
        )

        if result and result.grade_letter:
            published[course.id] = {
                'grade': result.grade_letter,
                'percentage': result.percentage,
            }
        elif (
            mid_result and final_result and assignments.exists() and attendance.exists()
            and all_assignments_graded
        ):
            assignment_average = sum(item.percentage for item in assignments) / assignments.count()
            attendance_percentage = attendance.filter(present=True).count() / attendance.count() * 100
            percentage = round(
                assignment_average * 0.10
                + attendance_percentage * 0.10
                + mid_result.percentage * 0.40
                + final_result.percentage * 0.40,
                2,
            )
            grade = 'A+' if percentage >= 80 else 'A' if percentage >= 70 else 'B' if percentage >= 60 else 'C' if percentage >= 50 else 'D' if percentage >= 40 else 'F'
            published[course.id] = {'grade': grade, 'percentage': percentage}

    return published


def get_student_dashboard_context(student_profile):
    # Only include courses that the student is enrolled in
    active_period = get_active_academic_period(student_profile)
    enrolled_courses = get_period_courses(student_profile, active_period)
    total_courses = enrolled_courses.count()
    refresh_student_course_results(student_profile, active_period)
    published_grades = get_published_course_grades(student_profile, enrolled_courses, active_period)

    # Filter grades, exam results, submissions, and attendance by enrolled courses
    assignment_grades = student_profile.grades.filter(course__in=enrolled_courses, academic_period=active_period)
    exam_results = student_profile.exam_results.filter(course__in=enrolled_courses)
    submissions = student_profile.submissions.filter(course__in=enrolled_courses, academic_period=active_period)
    attendance_records = student_profile.attendance_records.filter(course__in=enrolled_courses, academic_period=active_period)
    attendance_total = attendance_records.count()
    attendance_percentage = round(
        attendance_records.filter(present=True).count() / attendance_total * 100,
        1,
    ) if attendance_total else 0
    submitted_assignment_ids = submissions.filter(
        submission_type='assignment',
        assignment__isnull=False,
    ).values_list('assignment_id', flat=True)
    submitted_exam_ids = submissions.filter(
        submission_type='answer_sheet',
        exam__isnull=False,
    ).values_list('exam_id', flat=True)
    upcoming_assignments = Assignment.objects.filter(
        course__in=enrolled_courses,
        due_date__gte=date.today(),
        academic_period=active_period,
    ).exclude(id__in=submitted_assignment_ids).select_related("course").order_by("due_date", "title")[:5]
    upcoming_exams = Exam.objects.filter(
        course__in=enrolled_courses,
        is_open=True,
        academic_period=active_period,
    ).filter(
        models.Q(due_date__isnull=True) | models.Q(due_date__gte=date.today()),
    ).exclude(id__in=submitted_exam_ids).select_related('course').order_by('due_date', 'course__code', 'created_at')[:5]
    online_classes = OnlineClass.objects.filter(
        course__in=enrolled_courses,
        scheduled_end__gte=timezone.now(),
    ).select_related("course", "teacher").order_by("scheduled_start")[:5]
    scheduled_courses = enrolled_courses.exclude(
        attendance_start_time=None,
    ).exclude(
        attendance_end_time=None,
    )
    attendance_sessions = AttendanceSession.objects.filter(
        course__in=enrolled_courses,
        is_active=True,
        scheduled_start__isnull=False,
        scheduled_end__gte=timezone.now(),
    ).select_related('course').order_by('scheduled_start', 'course__code')
    # Keep the recent detailed rows for the live-attendance panel on the student dashboard.
    live_attendance_records = attendance_records.select_related('course').order_by('-date', 'course__code')[:50]

    insights = get_student_ai_insights(student_profile, published_grades)

    subjects = []
    course_performance = []
    for course in enrolled_courses:
        course_attendance = attendance_records.filter(course=course)
        attendance_total = course_attendance.count()
        attendance_percentage = round(
            course_attendance.filter(present=True).count() / attendance_total * 100,
            1,
        ) if attendance_total else 0
        course_grade = published_grades.get(course.id)
        course_performance.append({
            'code': course.code,
            'title': course.title,
            'percentage': course_grade['percentage'] if course_grade else None,
            'grade': course_grade['grade'] if course_grade else None,
        })
        subjects.append({
            "id": course.id,
            "code": course.code,
            "title": course.title,
            "teacher": course.teacher.full_name if course.teacher else "Not assigned",
            "attendance": f"{attendance_percentage}%",
            "last_grade": course_grade['grade'] if course_grade else "",
        })

    performance_summary = {
        "cgpa": insights["predicted_cgpa"],
        "avg_marks": insights["average_score"],
        "risk_courses": insights["risk_courses"],
        "status": insights["risk_level"],
    }

    # Return context restricted to enrolled courses
    return {
        "student_profile": student_profile,
        "courses": enrolled_courses,
        "total_courses": total_courses,
        "assignment_grades": assignment_grades,
        "exam_results": exam_results,
        "submissions": submissions,
        "attendance_records": attendance_records,
        "live_attendance_records": live_attendance_records,
        "attendance_percentage": attendance_percentage,
        "ai_insights": insights,
        "subjects": subjects,
        "course_performance": course_performance,
        "performance_summary": performance_summary,
        "grades": [
            {
                'course': course,
                'grade_letter': grade['grade'],
                'percentage': grade['percentage'],
            }
            for course in enrolled_courses
            if (grade := published_grades.get(course.id))
        ],
        "active_period": active_period,
        "recommendations": insights["recommended_courses"],
        "upcoming_assignments": upcoming_assignments,
        "upcoming_exams": upcoming_exams,
        "scheduled_courses": scheduled_courses,
        "attendance_sessions": attendance_sessions,
        "online_classes": online_classes,
            "teacher_notifications": TeacherNotification.objects.filter(student=student_profile).select_related('teacher', 'course')[:10],
    }