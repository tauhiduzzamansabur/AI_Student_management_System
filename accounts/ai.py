from collections import Counter

from .models import AssignmentGrade, AttendanceRecord, Student


def get_student_ai_insights(student_profile):
    attendance_records = student_profile.attendance_records.all()
    grades = student_profile.grades.all()

    if attendance_records.exists():
        present = attendance_records.filter(present=True).count()
        total = attendance_records.count()
        attendance_percentage = round((present / total) * 100, 1)
    else:
        attendance_percentage = 0.0

    if grades.exists():
        average_score = round(sum(g.percentage for g in grades) / grades.count(), 1)
    else:
        average_score = 0.0

    predicted_gpa = min(max((average_score / 25) + 0.5, 0.0), 4.0)

    course_scores = {}
    for grade in grades:
        course_scores.setdefault(grade.course.title, []).append(grade.percentage)

    course_averages = {course: round(sum(scores) / len(scores), 1) for course, scores in course_scores.items()}
    risk_courses = [course for course, avg in course_averages.items() if avg < 65]

    risk_level = 'Low' if predicted_gpa >= 3.0 and attendance_percentage >= 80 else 'Medium'
    if predicted_gpa < 2.0 or attendance_percentage < 70:
        risk_level = 'High'

    recommended_courses = [
        course for course, avg in sorted(course_averages.items(), key=lambda item: item[1], reverse=True)[:3]
        if avg >= 75
    ]

    predictions = {
        'attendance_percentage': attendance_percentage,
        'average_score': average_score,
        'predicted_gpa': predicted_gpa,
        'risk_courses': risk_courses,
        'risk_level': risk_level,
        'recommended_courses': recommended_courses,
    }

    if not grades.exists() and attendance_records.exists():
        predictions['recommendation_message'] = 'Submit your first assignment to start getting course recommendations.'
    elif not attendance_records.exists() and grades.exists():
        predictions['recommendation_message'] = 'Track attendance to improve AI risk predictions.'
    else:
        predictions['recommendation_message'] = 'Keep attending classes and submit assignments regularly for better predictions.'

    return predictions


def get_teacher_ai_insights(teacher_profile):
    courses = teacher_profile.courses.all() if hasattr(teacher_profile, 'courses') else []
    students = Student.objects.filter(courses__in=courses).distinct()

    if not students.exists():
        return {
            'student_count': 0,
            'average_attendance': 0.0,
            'average_score': 0.0,
            'at_risk_count': 0,
            'top_students': [],
            'at_risk_students': [],
        }

    insights_list = []
    total_attendance = 0.0
    total_score = 0.0
    attendance_count = 0
    score_count = 0

    for student in students:
        student_insights = get_student_ai_insights(student)
        insights_list.append((student, student_insights))
        if student_insights['attendance_percentage'] > 0:
            total_attendance += student_insights['attendance_percentage']
            attendance_count += 1
        if student_insights['average_score'] > 0:
            total_score += student_insights['average_score']
            score_count += 1

    average_attendance = round(total_attendance / attendance_count, 1) if attendance_count else 0.0
    average_score = round(total_score / score_count, 1) if score_count else 0.0
    at_risk_students = [
        {
            'name': student.full_name,
            'student_id': student.student_id,
            'risk_level': insights['risk_level'],
            'predicted_gpa': insights['predicted_gpa'],
        }
        for student, insights in insights_list
        if insights['risk_level'] != 'Low'
    ]
    top_students = [
        {
            'name': student.full_name,
            'student_id': student.student_id,
            'predicted_gpa': insights['predicted_gpa'],
        }
        for student, insights in sorted(insights_list, key=lambda item: item[1]['predicted_gpa'], reverse=True)[:5]
    ]

    return {
        'student_count': students.count(),
        'average_attendance': average_attendance,
        'average_score': average_score,
        'at_risk_count': len(at_risk_students),
        'at_risk_students': at_risk_students,
        'top_students': top_students,
    }


def get_admin_ai_insights():
    students = Student.objects.all()

    insights_list = []
    total_attendance = 0.0
    total_score = 0.0
    attendance_count = 0
    score_count = 0

    for student in students:
        student_insights = get_student_ai_insights(student)
        insights_list.append((student, student_insights))
        if student_insights['attendance_percentage'] > 0:
            total_attendance += student_insights['attendance_percentage']
            attendance_count += 1
        if student_insights['average_score'] > 0:
            total_score += student_insights['average_score']
            score_count += 1

    average_attendance = round(total_attendance / attendance_count, 1) if attendance_count else 0.0
    average_score = round(total_score / score_count, 1) if score_count else 0.0
    at_risk_students = [
        {
            'name': student.full_name,
            'student_id': student.student_id,
            'risk_level': insights['risk_level'],
            'predicted_gpa': insights['predicted_gpa'],
        }
        for student, insights in insights_list
        if insights['risk_level'] != 'Low'
    ]
    risk_by_department = {}
    for student, insights in insights_list:
        if insights['risk_level'] == 'High':
            risk_by_department.setdefault(student.department, 0)
            risk_by_department[student.department] += 1

    return {
        'student_count': students.count(),
        'average_attendance': average_attendance,
        'average_score': average_score,
        'at_risk_count': len(at_risk_students),
        'at_risk_students': at_risk_students[:5],
        'risk_by_department': risk_by_department,
    }
