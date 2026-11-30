import json
import os
from urllib import request as urlrequest

from django.conf import settings

from .models import AcademicPeriod, Assignment, AssignmentGrade, AttendanceRecord, CourseResult, Student
from .models import (
    AcademicPeriod,
    Assignment,
    AssignmentGrade,
    AttendanceRecord,
    Course,
    CourseResult,
    Exam,
    ExamResult,
    Student,
    Submission,
)
from .rag import generate_local_student_improvements, generate_teacher_insights


def generate_ai_chat_response(question, student=None, teacher=None):
    """Answer a chatbot question from the authenticated user's permitted context."""
    if settings.AI_PROVIDER != 'api' or not settings.AI_API_KEY:
        return None

    if student:
        courses = student.courses.select_related('teacher').all()
        context = {
            'role': 'student',
            'student': {
                'name': student.full_name,
                'student_id': student.student_id,
                'department': student.department,
                'semester': student.semester,
                'term': student.get_term_display(),
            },
            'courses': [f'{course.code} - {course.title}' for course in courses],
            'teachers': [
                {
                    'course': course.code,
                    'name': course.teacher.full_name if course.teacher else None,
                    'phone': course.teacher.phone if course.teacher else None,
                    'email': course.teacher.email if course.teacher else None,
                }
                for course in courses
            ],
            'attendance': [
                {
                    'course': record.course.code,
                    'present': record.present,
                    'date': str(record.date),
                }
                for record in AttendanceRecord.objects.filter(student=student).select_related('course')[:200]
            ],
            'upcoming_assignments': [
                {
                    'course': assignment.course.code,
                    'title': assignment.title,
                    'description': assignment.description,
                    'due_date': str(assignment.due_date),
                    'has_attachment': bool(assignment.file),
                }
                for assignment in Assignment.objects.filter(course__in=courses).select_related('course').order_by('due_date')[:100]
            ],
            'exams': [
                {
                    'course': exam.course.code,
                    'title': exam.title,
                    'type': exam.get_exam_type_display(),
                    'instructions': exam.instructions,
                    'due_date': str(exam.due_date) if exam.due_date else None,
                    'is_open': exam.is_open,
                    'has_question_paper': bool(exam.file),
                }
                for exam in Exam.objects.filter(course__in=courses).select_related('course').order_by('due_date', 'created_at')[:100]
            ],
            'assignments': [
                {
                    'course': grade.course.code,
                    'title': grade.assignment_name,
                    'percentage': round(grade.percentage, 1),
                }
                for grade in AssignmentGrade.objects.filter(student=student).select_related('course')[:100]
            ],
            'submissions': [
                {
                    'course': submission.course.code,
                    'type': submission.get_submission_type_display(),
                    'title': submission.title,
                    'submitted_on': str(submission.submitted_on),
                    'assignment': submission.assignment.title if submission.assignment else None,
                    'exam': submission.exam.title if submission.exam else None,
                }
                for submission in Submission.objects.filter(student=student).select_related('course', 'assignment', 'exam')[:100]
            ],
            'exam_results': [
                {
                    'course': result.course.code,
                    'exam_type': result.get_exam_type_display(),
                    'marks': result.marks_obtained,
                    'total': result.total_marks,
                    'percentage': round(result.percentage, 1),
                    'grade': result.grade_letter,
                }
                for result in ExamResult.objects.filter(student=student).select_related('course')[:100]
            ],
            'course_results': [
                {
                    'course': result.course.code,
                    'percentage': round(result.percentage, 1),
                    'grade': result.grade_letter,
                }
                for result in CourseResult.objects.filter(student=student).select_related('course')[:100]
            ],
        }
    elif teacher:
        courses = teacher.courses.all().order_by('code')
        context = {
            'role': 'teacher',
            'teacher': {'name': teacher.full_name},
            'courses': [f'{course.code} - {course.title}' for course in courses],
            'students': [
                {
                    'course': course.code,
                    'name': student.full_name,
                    'student_id': student.student_id,
                    'phone': student.phone,
                    'email': student.email,
                    'attendance_percentage': round(
                        AttendanceRecord.objects.filter(student=student, course=course, present=True).count()
                        / AttendanceRecord.objects.filter(student=student, course=course).count() * 100, 1
                    ) if AttendanceRecord.objects.filter(student=student, course=course).exists() else None,
                }
                for course in courses
                for student in course.students.all().order_by('full_name')
            ][:300],
            'assignments': [
                {
                    'course': assignment.course.code,
                    'title': assignment.title,
                    'description': assignment.description,
                    'due_date': str(assignment.due_date),
                    'has_attachment': bool(assignment.file),
                }
                for assignment in Assignment.objects.filter(course__in=courses).select_related('course').order_by('due_date')[:100]
            ],
            'exams': [
                {
                    'course': exam.course.code,
                    'title': exam.title,
                    'type': exam.get_exam_type_display(),
                    'instructions': exam.instructions,
                    'due_date': str(exam.due_date) if exam.due_date else None,
                    'is_open': exam.is_open,
                    'has_question_paper': bool(exam.file),
                }
                for exam in Exam.objects.filter(course__in=courses).select_related('course').order_by('due_date', 'created_at')[:100]
            ],
            'assignment_marks': [
                {
                    'course': grade.course.code,
                    'student': grade.student.full_name,
                    'assignment': grade.assignment_name,
                    'marks': grade.score,
                    'max_marks': grade.max_score,
                    'percentage': round(grade.percentage, 1),
                }
                for grade in AssignmentGrade.objects.filter(course__in=courses).select_related('course', 'student')[:200]
            ],
            'exam_results': [
                {
                    'course': result.course.code,
                    'student': result.student.full_name,
                    'exam_type': result.get_exam_type_display(),
                    'marks': result.marks_obtained,
                    'total': result.total_marks,
                    'percentage': round(result.percentage, 1),
                    'grade': result.grade_letter,
                }
                for result in ExamResult.objects.filter(course__in=courses).select_related('course', 'student')[:200]
            ],
            'course_results': [
                {
                    'course': result.course.code,
                    'student': result.student.full_name,
                    'percentage': round(result.percentage, 1),
                    'grade': result.grade_letter,
                }
                for result in CourseResult.objects.filter(course__in=courses).select_related('course', 'student')[:200]
            ],
        }
    else:
        return None

    system_message = (
        'You are EduMind, an AI academic-management assistant. Answer naturally and clearly using '
        'only the supplied context. Explain calculations when asked and distinguish assignments, '
        'exam question papers, student submissions, exam marks, and final course results. '
        'Students may receive only their own data; never reveal another student or teacher-only data. '
        'Students may receive phone numbers and email addresses only for teachers of their enrolled courses. '
        'Teachers may receive information only for their assigned courses and enrolled students, including '
        'those students phone numbers and email addresses. Never reveal contacts outside that relationship. '
        'Never invent missing facts, marks, dates, files, or policies. If the context does not answer '
        'the question, say exactly what is unavailable and suggest a useful question. '
        'For advice, give practical steps based on the supplied data.'
    )
    payload = json.dumps({
        'model': settings.AI_MODEL,
        'temperature': 0.2,
        'messages': [
            {'role': 'system', 'content': system_message},
            {'role': 'user', 'content': json.dumps({'question': question, 'context': context})},
        ],
    }).encode('utf-8')
    try:
        ai_request = urlrequest.Request(
            settings.AI_API_URL,
            data=payload,
            headers={'Authorization': f'Bearer {settings.AI_API_KEY}', 'Content-Type': 'application/json'},
            method='POST',
        )
        with urlrequest.urlopen(ai_request, timeout=12) as response:
            result = json.loads(response.read().decode('utf-8'))
        answer = result['choices'][0]['message']['content'].strip()
        return answer or None
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _ai_student_recommendations(student_profile, published_grades):
    active_period = AcademicPeriod.current()
    courses = student_profile.courses.all()
    data = []
    for course in courses:
        course_grades = AssignmentGrade.objects.filter(student=student_profile, course=course)
        assignments = Assignment.objects.filter(course=course)
        attendance = AttendanceRecord.objects.filter(student=student_profile, course=course)
        graded_titles = {grade.assignment_name.strip().lower() for grade in course_grades}
        missing_assignments = [assignment.title for assignment in assignments if assignment.title.strip().lower() not in graded_titles]
        data.append({
            'course': f'{course.code} - {course.title}',
            'course_result': published_grades.get(course.id),
            'attendance_percentage': round(
                attendance.filter(present=True).count() / attendance.count() * 100, 1
            ) if attendance.exists() else None,
            'assignments': [
                {'title': grade.assignment_name, 'percentage': round(grade.percentage, 1)}
                for grade in course_grades
            ],
            'missing_assignments': missing_assignments,
        })

    api_key = settings.AI_API_KEY
    if settings.AI_PROVIDER != 'api' or not api_key:
        return None, 'not_configured'

    prompt = {
        'student': student_profile.full_name,
        'active_period': (
            f'{active_period.get_term_display()} - {active_period.academic_year}'
            if active_period else 'Current period'
        ),
        'courses': data,
    }
    system_message = (
        'You are an academic support AI. Analyze only the supplied student data. '
        'Return valid JSON with an improvements array and a recommended_courses array. '
        'Each improvement must have message, course, priority. Give specific study topics '
        'based on course and assignment titles, but say when a topic cannot be inferred. '
        'Mention attendance, missing assignments, low assignment marks, and low course results '
        'when applicable. Never invent marks or course facts.'
    )
    payload = json.dumps({
        'model': settings.AI_MODEL,
        'temperature': 0.2,
        'response_format': {'type': 'json_object'},
        'messages': [
            {'role': 'system', 'content': system_message},
            {'role': 'user', 'content': json.dumps(prompt)},
        ],
    }).encode('utf-8')
    endpoint = settings.AI_API_URL
    try:
        ai_request = urlrequest.Request(
            endpoint,
            data=payload,
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            method='POST',
        )
        with urlrequest.urlopen(ai_request, timeout=12) as response:
            result = json.loads(response.read().decode('utf-8'))
        content = result['choices'][0]['message']['content']
        parsed = json.loads(content)
        improvements = [
            item for item in parsed.get('improvements', [])
            if isinstance(item, dict) and item.get('message')
        ][:8]
        recommendations = [str(item) for item in parsed.get('recommended_courses', [])][:5]
        if improvements:
            return (improvements, recommendations), 'generated'
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        pass
    return None, 'unavailable'


def get_student_ai_insights(student_profile, published_grades=None):
    attendance_records = student_profile.attendance_records.all()
    enrolled_courses = student_profile.courses.all()
    if published_grades is None:
        active_period = AcademicPeriod.current()
        result_filter = {
            'student': student_profile,
            'course__in': enrolled_courses,
            'grade_letter__gt': '',
        }
        if active_period:
            result_filter.update(
                academic_year=active_period.academic_year,
                semester=active_period.semester,
                term=active_period.term,
            )
        published_grades = {
            result.course_id: {'grade': result.grade_letter, 'percentage': result.percentage}
            for result in CourseResult.objects.filter(**result_filter)
        }

    attendance_total = attendance_records.count()
    attendance_percentage = round(
        attendance_records.filter(present=True).count() / attendance_total * 100,
        1,
    ) if attendance_total else 0.0
    average_score = round(
        sum(item['percentage'] for item in published_grades.values()) / len(published_grades),
        1,
    ) if published_grades else 0.0
    grade_points = {'A+': 4.0, 'A': 3.7, 'B': 3.0, 'C': 2.5, 'D': 2.0, 'F': 0.0}
    cgpa = round(
        sum(grade_points.get(item['grade'], 0.0) for item in published_grades.values()) / len(published_grades),
        2,
    ) if published_grades else 0.0
    course_names = {course.id: course.title for course in enrolled_courses}
    course_averages = {
        course_names[course_id]: round(item['percentage'], 1)
        for course_id, item in published_grades.items()
        if course_id in course_names
    }
    risk_courses = [course for course, average in course_averages.items() if average < 65]

    ai_recommendations, ai_status = _ai_student_recommendations(student_profile, published_grades)

    local_improvements, local_recommendations = generate_local_student_improvements(
        student_profile, published_grades,
    )
    improvement_ideas = local_improvements
    if attendance_percentage < 75:
        improvement_ideas.append('Attend more classes: your attendance is below 75%.')
    for course_name, average in sorted(course_averages.items(), key=lambda item: item[1]):
        if average < 65:
            improvement_ideas.append(f'Focus on {course_name}: current course result is {average}%.')
    if not improvement_ideas:
        improvement_ideas.append('Your current course results and attendance pattern are healthy.')
    recommendations = [
        course for course, average in sorted(course_averages.items(), key=lambda item: item[1], reverse=True)[:3]
        if average >= 75
    ]
    recommendations = local_recommendations or recommendations
    ai_generated = False
    if ai_recommendations:
        ai_improvements, ai_courses = ai_recommendations
        improvement_ideas = [item['message'] for item in ai_improvements]
        if ai_courses:
            recommendations = ai_courses
        ai_generated = True

    risk_level = 'Low' if cgpa >= 3.0 and attendance_percentage >= 80 else 'Medium'
    if cgpa < 2.0 or attendance_percentage < 70:
        risk_level = 'High'
    if not published_grades and attendance_records.exists():
        recommendation_message = 'Course recommendations will appear when results are published.'
    elif not attendance_records.exists() and published_grades:
        recommendation_message = 'Track attendance to improve course-risk analysis.'
    else:
        recommendation_message = 'Keep attending classes and review your published course results.'

    return {
        'attendance_percentage': attendance_percentage,
        'average_score': average_score,
        'predicted_cgpa': cgpa,
        'risk_courses': risk_courses,
        'risk_level': risk_level,
        'recommended_courses': recommendations,
        'improvement_ideas': improvement_ideas,
        'recommendation_message': recommendation_message,
        'ai_generated': ai_generated,
        'ai_status': ai_status if ai_generated else 'local_rag',
    }


def get_teacher_ai_insights(teacher_profile):
    courses = teacher_profile.courses.all() if hasattr(teacher_profile, 'courses') else []
    students = Student.objects.filter(courses__in=courses).distinct()
    insights_list = [(student, get_student_ai_insights(student)) for student in students]
    attendance_values = [insights['attendance_percentage'] for _, insights in insights_list if insights['attendance_percentage'] > 0]
    score_values = [insights['average_score'] for _, insights in insights_list if insights['average_score'] > 0]
    at_risk_students = [
        {'name': student.full_name, 'id': student.id, 'student_id': student.student_id,
         'risk_level': insights['risk_level'], 'predicted_cgpa': insights['predicted_cgpa']}
        for student, insights in insights_list if insights['risk_level'] != 'Low'
    ]
    top_students = [
        {'name': student.full_name, 'id': student.id, 'student_id': student.student_id,
         'predicted_cgpa': insights['predicted_cgpa']}
        for student, insights in sorted(insights_list, key=lambda item: item[1]['predicted_cgpa'], reverse=True)[:5]
    ]
    teaching_insights = generate_teacher_insights(teacher_profile)
    return {
        'student_count': students.count(),
        'average_attendance': round(sum(attendance_values) / len(attendance_values), 1) if attendance_values else 0.0,
        'average_score': round(sum(score_values) / len(score_values), 1) if score_values else 0.0,
        'at_risk_count': len(at_risk_students),
        'at_risk_students': at_risk_students,
        'top_students': top_students,
        **teaching_insights,
    }


def get_admin_ai_insights():
    students = Student.objects.all()
    insights_list = [(student, get_student_ai_insights(student)) for student in students]
    attendance_values = [insights['attendance_percentage'] for _, insights in insights_list if insights['attendance_percentage'] > 0]
    score_values = [insights['average_score'] for _, insights in insights_list if insights['average_score'] > 0]
    at_risk_students = [
        {'name': student.full_name, 'student_id': student.student_id,
         'risk_level': insights['risk_level'], 'predicted_cgpa': insights['predicted_cgpa']}
        for student, insights in insights_list if insights['risk_level'] != 'Low'
    ]
    risk_by_department = {}
    for student, insights in insights_list:
        if insights['risk_level'] == 'High':
            risk_by_department[student.department] = risk_by_department.get(student.department, 0) + 1
    return {
        'student_count': students.count(),
        'average_attendance': round(sum(attendance_values) / len(attendance_values), 1) if attendance_values else 0.0,
        'average_score': round(sum(score_values) / len(score_values), 1) if score_values else 0.0,
        'at_risk_count': len(at_risk_students),
        'at_risk_students': at_risk_students[:5],
        'risk_by_department': risk_by_department,
    }
