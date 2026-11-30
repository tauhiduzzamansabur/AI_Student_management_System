# Permission-aware academic chatbot logic. Query routing and response changes
# appear in the chatbot panel rendered from templates/base.html.
import re
from datetime import date

from django.db.models import Q

from .ai import generate_ai_chat_response, get_student_ai_insights
from .rag import generate_local_student_answer
from .models import Assignment, AssignmentGrade, AttendanceRecord, Course, CourseResult, Exam, ExamResult, Student, Submission, Teacher


def resolve_chatbot_student(user, student=None):
    if student:
        return student

    student = Student.objects.filter(email=user.email).first()
    if student:
        return student

    username = (user.get_username() or '').strip()
    if not username:
        return None

    student = Student.objects.filter(student_id__iexact=username).first()
    if student:
        return student

    name_matches = list(Student.objects.filter(full_name__icontains=username[:80])[:2])
    return name_matches[0] if len(name_matches) == 1 else None


def resolve_chatbot_teacher(user):
    return Teacher.objects.filter(email=user.email).first()


def answer_teacher_question(teacher, question):
    normalized = question.lower()
    courses = Course.objects.filter(teacher=teacher).select_related('teacher').order_by('code')
    if not courses.exists():
        return "No courses are assigned to your teacher profile yet."

    contact_question = any(word in normalized for word in ('phone', 'mobile', 'number', 'email', 'gmail', 'contact'))
    if contact_question and any(word in normalized for word in ('student', 'learner', 'class', 'roster', 'my students')):
        students = Student.objects.filter(courses__in=courses).distinct().order_by('full_name')
        if not students.exists():
            return "No students are enrolled in your assigned courses."
        return "Student contact details for your assigned courses:\n\n" + '\n'.join(
            f"- {student.full_name} ({student.student_id}) | Phone: {student.phone or 'not available'} | Email: {student.email or 'not available'}"
            for student in students
        )

    if any(word in normalized for word in ('help', 'what can', 'how can', 'commands')):
        return (
            "I can show your assigned courses and class rosters, summarize attendance, "
            "report assignment or exam marks, list deadlines, and identify students needing support."
        )

    if any(word in normalized for word in ('course', 'subject', 'class')) and not any(
        word in normalized for word in ('student', 'attendance', 'mark', 'grade', 'score', 'exam', 'assignment')
    ):
        return "Your assigned courses:\n\n" + '\n'.join(
            f"- {course.code} - {course.title}" for course in courses
        )

    course_code = re.search(r'\b[a-z]{2,}\s?-?\d{2,}\b', normalized)
    selected_courses = courses
    if course_code:
        selected_courses = courses.filter(code__iexact=course_code.group(0).replace(' ', ''))
    if not selected_courses.exists():
        return "That course is not assigned to you, or it could not be found in your teaching load."

    if any(phrase in normalized for phrase in (
        'who is taking',
        'who takes',
        'students taking',
        'students enrolled',
        'enrolled students',
        'class list',
        'student list',
        'list students',
        'my students',
        'roster',
    )):
        students = Student.objects.filter(courses__in=selected_courses).distinct().order_by('full_name')
        if not students.exists():
            return "No students are enrolled in the selected course(s)."
        return "Enrolled students:\n\n" + '\n'.join(
            f"{student.full_name} ({student.student_id})" for student in students
        )

    if any(word in normalized for word in ('attendance', 'present', 'absent')):
        records = AttendanceRecord.objects.filter(course__in=selected_courses)
        total = records.count()
        present = records.filter(present=True).count()
        percentage = round(present / total * 100, 1) if total else 0
        by_course = []
        for course in selected_courses:
            course_records = records.filter(course=course)
            course_total = course_records.count()
            course_present = course_records.filter(present=True).count()
            course_percentage = round(course_present / course_total * 100, 1) if course_total else 0
            by_course.append(f"{course.code}: {course_percentage}%")
        return (
            f"Attendance summary: {percentage}% overall ({present}/{total} present records).\n\n"
            + '\n'.join(f'- {item}' for item in by_course)
        )

    if any(word in normalized for word in ('deadline', 'due', 'assignment', 'upcoming')):
        assignments = Assignment.objects.filter(course__in=selected_courses, due_date__gte=date.today()).select_related('course').order_by('due_date')[:8]
        if not assignments:
            return "There are no upcoming assignment deadlines in the selected course(s)."
        return "Upcoming assignments:\n\n" + '\n'.join(
            f"{assignment.course.code} - {assignment.title} due {assignment.due_date}" for assignment in assignments
        )

    if any(word in normalized for word in ('exam', 'test')):
        scheduled = Exam.objects.filter(course__in=selected_courses, is_open=True).select_related('course').order_by('due_date')[:8]
        results = ExamResult.objects.filter(course__in=selected_courses).select_related('student', 'course').order_by('-entered_on')[:10]
        lines = [
            f"- {exam.course.code} - {exam.title} ({exam.get_exam_type_display()})"
            f"{f' due {exam.due_date}' if exam.due_date else ''}"
            for exam in scheduled
        ]
        lines.extend(
            f"{exam.course.code}: {exam.student.full_name} {exam.marks_obtained}/{exam.total_marks} ({exam.grade_letter or 'ungraded'})"
            for exam in results
        )
        return "Exam overview:\n\n" + '\n'.join(lines) if lines else "No exam schedule or marks have been recorded in the selected course(s)."

    if any(word in normalized for word in ('performance', 'performing', 'top student', 'weak student')):
        students = Student.objects.filter(courses__in=selected_courses).distinct().order_by('full_name')
        performance = []
        for student in students:
            grades = AssignmentGrade.objects.filter(student=student, course__in=selected_courses)
            records = AttendanceRecord.objects.filter(student=student, course__in=selected_courses)
            average = round(sum(grade.percentage for grade in grades) / grades.count(), 1) if grades.exists() else 0
            attendance = round(records.filter(present=True).count() / records.count() * 100, 1) if records.exists() else 0
            performance.append((average, attendance, student))
        if not performance:
            return "No student performance data is available in the selected course(s)."
        performance.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return "Student performance:\n\n" + '\n'.join(
            f"{student.full_name} ({student.student_id}) - marks {average}%, attendance {attendance}%"
            for average, attendance, student in performance[:15]
        )

    if any(word in normalized for word in ('mark', 'grade', 'score', 'result', 'performance')):
        grades = AssignmentGrade.objects.filter(course__in=selected_courses).select_related('student', 'course')
        results = CourseResult.objects.filter(course__in=selected_courses).select_related('student', 'course')
        if not grades.exists() and not results.exists():
            return "No assignment or course marks have been recorded in the selected course(s)."
        assignment_average = round(sum(grade.percentage for grade in grades) / grades.count(), 1) if grades.exists() else 0
        result_average = round(sum(result.percentage for result in results) / results.count(), 1) if results.exists() else 0
        return (
            "Marks summary:\n\n"
            f"- assignment average {assignment_average}%\n"
            f"- course-result average {result_average}%\n"
            f"- Recorded assignment marks: {grades.count()}\n"
            f"- Recorded course results: {results.count()}"
        )

    if any(word in normalized for word in ('risk', 'weak', 'support', 'improve')):
        students = Student.objects.filter(courses__in=selected_courses).distinct()
        at_risk = []
        for student in students:
            insights = get_student_ai_insights(student)
            if insights['risk_level'] != 'Low':
                at_risk.append(f"{student.full_name} ({insights['risk_level']}, attendance {insights['attendance_percentage']}%)")
        return (
            "Students needing support:\n\n" + '\n'.join(f'- {item}' for item in at_risk)
            if at_risk else "No high-risk students were identified in the selected course(s)."
        )

    return "I can't answer this question from your teaching records. Ask about assigned courses, students, attendance, assignments, exams, marks, or performance."


def answer_project_question(user, question, student=None):
    question = question.strip()
    normalized = question.lower().replace('attendence', 'attendance')
    if not question:
        return "Ask about courses, attendance, marks, suggestions, or a permitted student profile."

    teacher = resolve_chatbot_teacher(user)
    if teacher:
        return generate_ai_chat_response(normalized, teacher=teacher) or answer_teacher_question(teacher, normalized)

    student = resolve_chatbot_student(user, student)
    personal_attendance_question = (
        any(word in normalized for word in ('attendance', 'present', 'absent'))
        and any(word in normalized for word in ('my', 'i', 'me', 'mine'))
    )

    if personal_attendance_question and student:
        insights = get_student_ai_insights(student)
        records = AttendanceRecord.objects.filter(student=student)
        absent = records.filter(present=False).count()
        return f"Your attendance is {insights['attendance_percentage']}% ({absent} absent record(s))."

    roster_question = any(phrase in normalized for phrase in (
        'who is taking',
        'who takes',
        'students taking',
        'students enrolled',
        'who enrolled',
        'enrolled students',
    ))
    if roster_question:
        if not student:
            return "I could not find your student profile for that query."
        return "Class rosters are private and are available to the assigned teacher."

    if any(word in normalized for word in ('help', 'what can', 'how can', 'commands')):
        return (
            "I can search courses and answer questions about:\n\n"
            "- My courses and teachers\n"
            "- Attendance\n"
            "- Assignments, instructions, deadlines, attachments, and submissions\n"
            "- Assignment marks\n"
            "- Mid Term and Final Term exams\n"
            "- Exam marks, grades, and final course results\n"
            "- Suggestions for improvement"
        )

    if student:
        enrolled_courses = student.courses.select_related('teacher').all().order_by('code')

        contact_question = any(word in normalized for word in ('phone', 'mobile', 'number', 'email', 'gmail', 'contact'))
        if contact_question and any(word in normalized for word in ('teacher', 'teachers', 'instructor', 'faculty')):
            teachers = [course.teacher for course in enrolled_courses if course.teacher]
            unique_teachers = {teacher.id: teacher for teacher in teachers}.values()
            if not unique_teachers:
                return 'No teacher contact details are available for your enrolled courses.'
            return 'Teacher contact details for your courses:\n\n' + '\n'.join(
                f"- {teacher.full_name} | Phone: {teacher.phone or 'not available'} | Email: {teacher.email or 'not available'}"
                for teacher in unique_teachers
            )

        if any(phrase in normalized for phrase in ('my teacher', 'my teachers', 'teacher list', 'instructor', 'all teachers')):
            teachers = [
                f"- {course.code} - {course.title}: {course.teacher.full_name if course.teacher else 'Teacher not assigned'}"
                for course in enrolled_courses
            ]
            return 'Your teachers by course:\n\n' + '\n'.join(teachers) if teachers else 'No enrolled courses or teachers are available.'

        if any(phrase in normalized for phrase in ('my course', 'my courses', 'course list', 'subjects', 'all courses', 'all course')):
            return 'Your courses:\n\n' + '\n'.join(
                f'- {course.code} - {course.title}' for course in enrolled_courses
            ) if enrolled_courses.exists() else 'You are not enrolled in any course yet.'

        if any(word in normalized for word in ('assignment', 'assignments')) and not any(
            word in normalized for word in ('mark', 'grade', 'score', 'result', 'deadline', 'due', 'submit')
        ):
            assignments = Assignment.objects.filter(course__in=enrolled_courses).select_related('course').order_by('due_date', 'title')[:20]
            if not assignments:
                return 'No assignments have been created for your courses yet.'
            return 'Your assignments:\n\n' + '\n'.join(
                f'- {item.course.code} - {item.title} | Due: {item.due_date} | '
                f'{item.description or "No instructions"} | Attachment: {"available" if item.file else "not available"}'
                for item in assignments
            )

        if (
            any(phrase in normalized for phrase in ('assignment mark', 'assignment grade', 'assignment score', 'assignment result'))
            or ('assignment' in normalized and any(word in normalized for word in ('mark', 'marks', 'grade', 'grades', 'score', 'scores', 'result', 'results')))
        ):
            grades = AssignmentGrade.objects.filter(student=student, course__in=enrolled_courses).select_related('course').order_by('-date')[:30]
            if not grades:
                return 'No assignment marks have been recorded for you yet.'
            return 'Your assignment marks:\n\n' + '\n'.join(
                f'- {grade.course.code} - {grade.assignment_name}: {grade.score}/{grade.max_score} ({grade.percentage:.1f}%)'
                for grade in grades
            )

        if any(word in normalized for word in ('exam', 'exams', 'test')) and not any(
            word in normalized for word in ('mark', 'grade', 'score', 'result')
        ):
            exams = Exam.objects.filter(course__in=enrolled_courses).select_related('course').order_by('due_date', 'created_at')[:20]
            if not exams:
                return 'No exams have been created for your courses yet.'
            return 'Your exams:\n\n' + '\n'.join(
                f'- {exam.course.code} - {exam.title} ({exam.get_exam_type_display()}) | '
                f'Due: {exam.due_date or "No deadline"} | '
                f'Question paper: {"available" if exam.file else "not available"}'
                for exam in exams
            )

        if any(phrase in normalized for phrase in ('exam mark', 'exam grade', 'exam score', 'exam result', 'my result')):
            results = ExamResult.objects.filter(student=student, course__in=enrolled_courses).select_related('course').order_by('-entered_on')[:30]
            if not results:
                return 'No exam marks have been recorded for you yet.'
            return 'Your exam marks:\n\n' + '\n'.join(
                f'- {result.course.code} - {result.get_exam_type_display()}: '
                f'{result.marks_obtained}/{result.total_marks} ({result.percentage:.1f}%), grade {result.grade_letter or result.marks_grade}'
                for result in results
            )

        if any(phrase in normalized for phrase in ('my grade', 'my grades', 'course grade', 'course result', 'final result')):
            results = CourseResult.objects.filter(student=student, course__in=enrolled_courses).select_related('course').order_by('-entered_on')[:30]
            if not results:
                return 'No final course grades have been published for you yet.'
            return 'Your course grades:\n\n' + '\n'.join(
                f'- {result.course.code} - {result.course.title}: {result.percentage:.1f}%, grade {result.grade_letter or "not assigned"}'
                for result in results
            )

        if any(phrase in normalized for phrase in ('my submission', 'my submissions', 'submitted work', 'submitted assignment')):
            submissions = Submission.objects.filter(student=student, course__in=enrolled_courses).select_related('course', 'assignment', 'exam').order_by('-submitted_on')[:30]
            if not submissions:
                return 'You have not submitted any work yet.'
            return 'Your submissions:\n\n' + '\n'.join(
                f'- {submission.course.code} - {submission.title} ({submission.get_submission_type_display()}) submitted on {submission.submitted_on:%b %d, %Y %I:%M %p}'
                for submission in submissions
            )

    ai_response = generate_ai_chat_response(normalized, student=student)
    if ai_response:
        return ai_response
    if student:
        rag_response = generate_local_student_answer(student, normalized)
        if rag_response:
            return rag_response

    enrolled_courses = student.courses.all() if student else Course.objects.none()
    if not student:
        return "I could not find your student profile for that query."

    course_matches = enrolled_courses.filter(title__icontains=question) | enrolled_courses.filter(code__icontains=question)
    if not course_matches.exists():
        ignored_words = {'show', 'find', 'search', 'course', 'courses', 'subject', 'subjects', 'details', 'about', 'the'}
        search_terms = [term for term in re.findall(r'[\w-]+', normalized) if term not in ignored_words and len(term) > 2]
        if search_terms:
            course_query = Q()
            for term in search_terms:
                course_query |= Q(code__icontains=term) | Q(title__icontains=term)
            course_matches = enrolled_courses.filter(course_query)
    if course_matches.exists():
        courses = list(course_matches.select_related('teacher').distinct()[:5])
        return "Courses found: " + "; ".join(
            f"{course.code} - {course.title} (teacher: {course.teacher.full_name if course.teacher else 'not assigned'})"
            for course in courses
        )

    if student and any(phrase in normalized for phrase in ("my profile", "my student profile", "my details")):
        return f"Your profile: {student.full_name} ({student.student_id}), {student.department}, semester {student.semester}."
    if any(word in normalized for word in ("help", "what can", "how can", "commands")):
        return (
            "I can search courses and teachers, show assignment deadlines and exam results, "
            "summarize attendance or marks, suggest improvements, and show profiles you are allowed to view."
        )

    if any(word in normalized for word in ("deadline", "due", "assignment", "upcoming")):
        assignments = Assignment.objects.filter(course__in=enrolled_courses, due_date__gte=date.today()).select_related('course').order_by('due_date')[:5]
        grades = AssignmentGrade.objects.filter(student=student, due_date__gte=date.today()).select_related('course').order_by('due_date')[:5] if student else []
        items = list(assignments) or list(grades)
        if not items:
            return "There are no upcoming assignment deadlines recorded."
        return "Upcoming work: " + "; ".join(
            f"{item.course.code} - {getattr(item, 'title', getattr(item, 'assignment_name', 'Assignment'))} due {item.due_date}"
            for item in items
        )

    if any(word in normalized for word in ("exam", "test", "semester result")):
        if not student:
            return "I could not find a student profile for this account."
        exams = ExamResult.objects.filter(student=student).select_related('course').order_by('-entered_on')[:8]
        if not exams:
            return "No exam results are recorded for your profile yet."
        return "Exam results: " + "; ".join(
            f"{exam.course.code} {exam.get_exam_type_display()}: {exam.marks_obtained}/{exam.total_marks} ({exam.grade_letter or 'ungraded'})"
            for exam in exams
        )

    if any(word in normalized for word in ("teacher", "instructor", "faculty")):
        teachers = enrolled_courses.exclude(teacher=None).select_related('teacher').order_by('code')[:10]
        if not teachers:
            return "No teacher assignments are recorded yet."
        return "Teacher assignments: " + "; ".join(
            f"{course.code} - {course.teacher.full_name}" for course in teachers
        )

    if any(word in normalized for word in ("attendance", "present", "absent")) and student:
        insights = get_student_ai_insights(student)
        records = AttendanceRecord.objects.filter(student=student).select_related('course')
        absent = records.filter(present=False).count()
        return f"Your attendance is {insights['attendance_percentage']}% ({absent} absent record(s))."

    if any(word in normalized for word in ("mark", "grade", "score", "result")) and student:
        insights = get_student_ai_insights(student)
        return f"Your assignment average is {insights['average_score']}%."

    if any(word in normalized for word in ("suggest", "improve", "recommend")) and student:
        insights = get_student_ai_insights(student)
        return "Suggestions: " + " ".join(insights['improvement_ideas'])

    profile_match = re.search(r"(?:profile|student)\s+(?:of\s+)?([\w .'-]+)", question, re.IGNORECASE)
    if profile_match:
        requested_name = profile_match.group(1).strip()
        target = Student.objects.filter(full_name__icontains=requested_name).first()
        if not target:
            return "I could not find that student."
        if not (user.is_staff or user.is_superuser or target.email == user.email):
            return "You do not have permission to view that student profile."
        return f"{target.full_name} ({target.student_id}) studies {target.department}, semester {target.semester}."

    if "course" in normalized or "subject" in normalized:
        courses = enrolled_courses.select_related('teacher').order_by("code")[:10]
        if not courses:
            return "No courses are available yet."
        return "Available courses: " + "; ".join(
            f"{course.code} - {course.title}" for course in courses
        )

    return "I can't answer this question from your student records. Ask about your courses, teachers, attendance, assignments, assignment marks, exams, submissions, grades, or results."
