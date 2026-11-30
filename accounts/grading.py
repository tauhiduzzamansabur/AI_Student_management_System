# Shared grade calculation service. Weight or grade-scale changes here affect
# teacher results, exam results, student reports, and CGPA/SGPA displays.
from django.core.cache import cache

from .models import AcademicPeriod, AssignmentGrade, AttendanceRecord, CourseResult, ExamResult, Student


GRADE_POINTS = (
    (80, 'A+', 4.0),
    (70, 'A', 3.7),
    (60, 'B', 3.0),
    (50, 'C', 2.5),
    (40, 'D', 2.0),
    (0, 'F', 0.0),
)


def grade_from_percentage(percentage):
    for minimum, letter, point in GRADE_POINTS:
        if percentage >= minimum:
            return letter, point
    return 'F', 0.0


def calculate_course_result(student, course, academic_year, semester, term, teacher=None):
    """Create/update a result when complete, or when the academic period is closed."""
    assignments = AssignmentGrade.objects.filter(student=student, course=course)
    required_assignments = course.assignments.all()
    graded_names = {grade.assignment_name.strip().lower() for grade in assignments}
    all_assignments_graded = required_assignments.exists() and all(
        assignment.title.strip().lower() in graded_names
        for assignment in required_assignments
    )
    attendance = AttendanceRecord.objects.filter(student=student, course=course)
    mid_term = ExamResult.objects.filter(
        student=student, course=course, academic_year=academic_year,
        semester=semester, term=term, exam_type='mid_term',
    ).first()
    final_term = ExamResult.objects.filter(
        student=student, course=course, academic_year=academic_year,
        semester=semester, term=term, exam_type='final_term',
    ).first()

    period = AcademicPeriod.objects.filter(
        academic_year=academic_year,
        semester=semester,
        term=term,
    ).first()
    period_is_closed = bool(period and not period.is_active)
    complete = all_assignments_graded and attendance.exists() and mid_term and final_term
    if not complete and not period_is_closed:
        return None

    assignment_average = (
        sum(grade.percentage for grade in assignments) / assignments.count()
        if assignments.exists() else 0
    )
    attendance_percentage = (
        attendance.filter(present=True).count() / attendance.count() * 100
        if attendance.exists() else 0
    )
    final_percentage = round(
        assignment_average * 0.10
        + attendance_percentage * 0.10
        + (mid_term.percentage * 0.40 if mid_term else 0)
        + (final_term.percentage * 0.40 if final_term else 0),
        2,
    )
    grade_letter, _ = grade_from_percentage(final_percentage)
    result, _ = CourseResult.objects.update_or_create(
        student=student,
        course=course,
        academic_year=academic_year,
        semester=semester,
        term=term,
        defaults={
            'marks_obtained': final_percentage,
            'total_marks': 100,
            'grade_letter': grade_letter,
            'remarks': 'Automatically calculated from assignments, attendance, mid-term, and final-term marks.',
            'teacher': teacher or course.teacher,
        },
    )
    cache.delete(f'local-rag-documents:{student.pk}')
    return result


def refresh_student_course_results(student, period):
    """Backfill/update automatic results from marks already stored for a period."""
    for course in student.courses.all():
        calculate_course_result(
            student,
            course,
            period.academic_year,
            period.semester,
            period.term,
            course.teacher,
        )


def clear_student_ai_cache(student):
    cache.delete(f'local-rag-documents:{student.pk}')
