# Teacher dashboard context and assigned-course data. Query changes here affect
# the teacher home page and its course/student summary cards.
from .ai import get_teacher_ai_insights
from django.db.models import Q
from .student import get_active_academic_period
from .models import AcademicEnrollment, Assignment, Course, Exam, Student, Submission, Teacher, TeacherNotification


def get_teacher_dashboard_context(teacher_profile):
    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    ai_insights = get_teacher_ai_insights(teacher_profile)
    active_period = get_active_academic_period()
    students = Student.objects.filter(
        academic_enrollments__course__in=courses,
        academic_enrollments__academic_period=active_period,
        academic_enrollments__is_active=True,
    ).distinct()
    pending_work = []
    for course in courses:
        enrolled_students = Student.objects.filter(
            academic_enrollments__course=course,
            academic_enrollments__academic_period=active_period,
            academic_enrollments__is_active=True,
        ).order_by('full_name')
        assignment_query = Assignment.objects.filter(course=course)
        if active_period:
            assignment_query = assignment_query.filter(academic_period=active_period)
        for assignment in assignment_query.order_by('due_date', 'title'):
            for student in enrolled_students:
                has_submission = Submission.objects.filter(
                    student=student,
                    course=course,
                    submission_type='assignment',
                ).filter(
                    Q(assignment=assignment)
                    | Q(assignment__isnull=True, title__iexact=assignment.title)
                ).exists()
                if has_submission:
                    continue
                pending_work.append({
                    'kind': 'assignment',
                    'item': assignment,
                    'student': student,
                    'course': course,
                })
        exam_query = Exam.objects.filter(course=course, is_open=True)
        if active_period:
            exam_query = exam_query.filter(academic_period=active_period)
        for exam in exam_query.order_by('due_date', 'created_at'):
            for student in enrolled_students:
                has_submission = Submission.objects.filter(
                    student=student,
                    course=course,
                    submission_type='answer_sheet',
                ).filter(
                    Q(exam=exam)
                    | Q(exam__isnull=True, exam_type=exam.exam_type, title__iexact=exam.title)
                ).exists()
                if has_submission:
                    continue
                pending_work.append({
                    'kind': 'exam',
                    'item': exam,
                    'student': student,
                    'course': course,
                })

    return {
        "teacher": teacher_profile,
        "total_students": students.count(),
        "departments": students.values_list("department", flat=True).distinct(),
        "courses": courses,
        "ai_insights": ai_insights,
        "pending_work": pending_work,
        "teacher_notifications": TeacherNotification.objects.filter(teacher=teacher_profile).select_related('student', 'course')[:10],
    }
