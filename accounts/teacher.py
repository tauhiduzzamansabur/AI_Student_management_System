from .ai import get_teacher_ai_insights
from .models import Course, Student, Teacher


def get_teacher_dashboard_context(teacher_profile):
    courses = Course.objects.filter(teacher=teacher_profile).order_by('code')
    students = Student.objects.filter(courses__in=courses).distinct()
    ai_insights = get_teacher_ai_insights(teacher_profile)

    return {
        "teacher": teacher_profile,
        "total_students": students.count(),
        "departments": students.values_list("department", flat=True).distinct(),
        "courses": courses,
        "ai_insights": ai_insights,
    }
