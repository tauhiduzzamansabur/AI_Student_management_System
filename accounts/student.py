from .ai import get_student_ai_insights
from .models import Student


def get_student_dashboard_context(student_profile):
    # Only include courses that the student is enrolled in
    enrolled_courses = student_profile.courses.all()
    total_courses = enrolled_courses.count()

    # Filter grades, exam results, submissions, and attendance by enrolled courses
    assignment_grades = student_profile.grades.filter(course__in=enrolled_courses)
    exam_results = student_profile.exam_results.filter(course__in=enrolled_courses)
    submissions = student_profile.submissions.filter(course__in=enrolled_courses)
    attendance_records = student_profile.attendance_records.filter(course__in=enrolled_courses)

    insights = get_student_ai_insights(student_profile)

    # Return context restricted to enrolled courses
    return {
        "student_profile": student_profile,
        "courses": enrolled_courses,
        "total_courses": total_courses,
        "assignment_grades": assignment_grades,
        "exam_results": exam_results,
        "submissions": submissions,
        "attendance_records": attendance_records,
        "ai_insights": insights,
    }