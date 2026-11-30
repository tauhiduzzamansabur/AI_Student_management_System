# Local retrieval layer for academic context and recommendations. Changes here
# affect the evidence supplied to student-facing AI answers.
from datetime import date

from django.core.cache import cache

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
except ImportError:
    TfidfVectorizer = None
    cosine_similarity = None

from .models import AcademicPeriod, Assignment, AssignmentGrade, AttendanceRecord, CourseResult, Exam, ExamResult, Submission


def _student_documents(student):
    cache_key = f'local-rag-documents:{student.pk}'
    cached_documents = cache.get(cache_key)
    if cached_documents is not None:
        return cached_documents
    documents = []
    for course in student.courses.all():
        records = AttendanceRecord.objects.filter(student=student, course=course)
        attendance = round(records.filter(present=True).count() / records.count() * 100, 1) if records.exists() else None
        documents.append({
            'kind': 'course',
            'course': course.code,
            'text': f'Course {course.code} {course.title}. Attendance {attendance if attendance is not None else "not recorded"} percent.',
        })

        for assignment in Assignment.objects.filter(course=course):
            grade = AssignmentGrade.objects.filter(
                student=student, course=course, assignment_name__iexact=assignment.title,
            ).first()
            status = f'graded {grade.percentage:.1f} percent' if grade else 'not submitted or not graded'
            documents.append({
                'kind': 'assignment',
                'course': course.code,
                'text': f'Assignment {assignment.title} for {course.code} {course.title}: {status}. Due {assignment.due_date}. Instructions: {assignment.description or "No instructions provided"}. Attachment available: {bool(assignment.file)}.',
            })

        for exam in Exam.objects.filter(course=course, is_open=True):
            submission = Submission.objects.filter(student=student, exam=exam).first()
            status = 'submitted' if submission else 'pending submission'
            due = str(exam.due_date) if exam.due_date else 'no deadline set'
            documents.append({
                'kind': 'exam',
                'course': course.code,
                'text': f'Exam {exam.title} ({exam.get_exam_type_display()}) for {course.code}: {status}. Due {due}. Instructions: {exam.instructions or "No instructions provided"}. Question paper available: {bool(exam.file)}.',
            })

        for grade in AssignmentGrade.objects.filter(student=student, course=course):
            documents.append({
                'kind': 'assignment_result',
                'course': course.code,
                'text': f'Assignment result {grade.assignment_name} in {course.code} {course.title}: {grade.percentage:.1f} percent.',
            })

        for result in CourseResult.objects.filter(student=student, course=course):
            documents.append({
                'kind': 'course_result',
                'course': course.code,
                'text': f'Course result for {course.code} {course.title}: {result.percentage:.1f} percent, grade {result.grade_letter or "not assigned"}.',
            })

        for result in ExamResult.objects.filter(student=student, course=course):
            documents.append({
                'kind': 'exam_result',
                'course': course.code,
                'text': f'{result.get_exam_type_display()} result for {course.code}: {result.percentage:.1f} percent, grade {result.grade_letter or "not assigned"}.',
            })
        for submission in Submission.objects.filter(student=student, course=course).select_related('assignment', 'exam'):
            item = submission.assignment.title if submission.assignment else submission.exam.title if submission.exam else submission.title
            documents.append({
                'kind': 'submission',
                'course': course.code,
                'text': f'Submission for {item} in {course.code}: {submission.get_submission_type_display()} submitted on {submission.submitted_on}.',
            })
    cache.set(cache_key, documents, timeout=45)
    return documents


def retrieve_student_context(student, question, limit=6):
    documents = _student_documents(student)
    if not documents:
        return []
    if TfidfVectorizer is None:
        query_words = set(question.lower().split())
        ranked = sorted(
            documents,
            key=lambda document: len(query_words & set(document['text'].lower().split())),
            reverse=True,
        )
        return ranked[:limit]
    vectorizer = TfidfVectorizer(stop_words='english', ngram_range=(1, 2))
    matrix = vectorizer.fit_transform([document['text'] for document in documents])
    query = vectorizer.transform([question])
    scores = cosine_similarity(query, matrix).ravel()
    ranked = sorted(zip(scores, documents), key=lambda item: item[0], reverse=True)
    return [document for score, document in ranked[:limit] if score > 0] or documents[:limit]


def generate_local_student_improvements(student, published_grades):
    improvements = []
    recommendations = []
    for course in student.courses.all():
        attendance = AttendanceRecord.objects.filter(student=student, course=course)
        attendance_percentage = round(
            attendance.filter(present=True).count() / attendance.count() * 100, 1,
        ) if attendance.exists() else None
        if attendance_percentage is not None and attendance_percentage < 75:
            improvements.append(
                f'{course.code}: attendance is {attendance_percentage}%. Attend the next classes and review missed lecture topics with your teacher.'
            )

        result = published_grades.get(course.id)
        if result and result['percentage'] < 60:
            improvements.append(
                f'{course.code}: course result is {result["percentage"]:.1f}%. Review the core topics in {course.title} and ask your teacher for a topic-level review plan.'
            )

        assignments = Assignment.objects.filter(course=course)
        grades = AssignmentGrade.objects.filter(student=student, course=course)
        graded_names = {grade.assignment_name.strip().lower() for grade in grades}
        for assignment in assignments:
            if assignment.title.strip().lower() not in graded_names and assignment.due_date < date.today():
                improvements.append(f'{course.code}: complete the missing assignment "{assignment.title}" and ask for feedback.')
        for grade in grades:
            if grade.percentage < 60:
                improvements.append(
                    f'{course.code}: assignment "{grade.assignment_name}" is {grade.percentage:.1f}%. Revisit the concepts covered by this assignment and redo similar practice problems.'
                )

        if result and result['percentage'] >= 75:
            recommendations.append(f'{course.code} {course.title}: continue with advanced practice and peer support.')

    return improvements[:8], recommendations[:5]


def generate_local_student_answer(student, question):
    context = retrieve_student_context(student, question)
    if not context:
        return 'No relevant academic records were found for that question.'
    lowered = question.lower()
    if any(word in lowered for word in ('grade', 'grades', 'mark', 'marks', 'result', 'results', 'performance')):
        from .student import get_active_academic_period, get_published_course_grades

        period = AcademicPeriod.current()
        courses = student.courses.all().order_by('code')
        published_grades = get_published_course_grades(
            student,
            courses,
            get_active_academic_period(student),
        )
        summaries = []
        for course in courses:
            course_results = CourseResult.objects.filter(student=student, course=course)
            exams = ExamResult.objects.filter(student=student, course=course).order_by('-entered_on', '-id')
            if period:
                course_results = course_results.filter(
                    academic_year=period.academic_year,
                    semester=period.semester,
                    term=period.term,
                )
                exams = exams.filter(
                    academic_year=period.academic_year,
                    semester=period.semester,
                    term=period.term,
                )
                if not course_results.exists() and not exams.exists():
                    exams = ExamResult.objects.filter(
                        student=student,
                        course=course,
                        semester=1,
                        term='fall',
                    ).order_by('-entered_on', '-id')
            course_result = course_results.first()
            exam_summary = ', '.join(
                f'{exam.get_exam_type_display()} exam {exam.percentage:.1f}% ({exam.grade_letter or "not graded"})'
                for exam in exams[:3]
            )
            published_grade = published_grades.get(course.id)
            if published_grade:
                summaries.append(
                    f'{course.code} {course.title}: course grade {published_grade["grade"]}, '
                    f'course marks {published_grade["percentage"]:.1f}%. '
                    + (f'Exam components: {exam_summary}.' if exam_summary else '')
                )
            elif exam_summary:
                missing_assignments = [
                    assignment.title for assignment in Assignment.objects.filter(course=course)
                    if not AssignmentGrade.objects.filter(
                        student=student, course=course,
                        assignment_name__iexact=assignment.title,
                    ).exists()
                ]
                pending = f' Missing assignments: {", ".join(missing_assignments)}.' if missing_assignments else ''
                summaries.append(
                    f'{course.code} {course.title}: course grade not published yet. '
                    f'Exam components only: {exam_summary}.{pending}'
                )
        if summaries:
            period_label = f'{period.get_term_display()} {period.academic_year}' if period else 'current period'
            return f'Academic results for {period_label}:\n\n' + '\n'.join(f'- {summary}' for summary in summaries)
        return (
            'No published course grade is available for the active academic period. '
            'Exam, assignment, and attendance records are available, but they are not a final course grade.'
        )
    if any(word in lowered for word in ('improve', 'suggest', 'recommend', 'weak', 'help')):
        period = AcademicPeriod.current()
        results = CourseResult.objects.filter(student=student, grade_letter__gt='')
        if period:
            results = results.filter(
                academic_year=period.academic_year,
                semester=period.semester,
                term=period.term,
            )
        published_grades = {
            result.course_id: {'grade': result.grade_letter, 'percentage': result.percentage}
            for result in results
        }
        improvements, _ = generate_local_student_improvements(student, published_grades)
        if improvements:
            return 'Here are practical suggestions based on your records:\n\n' + '\n'.join(f'- {item}' for item in improvements[:5])
    if any(word in lowered for word in ('attendance', 'present', 'absent')):
        attendance = [item for item in context if item['kind'] == 'course']
        return 'Your attendance summary:\n\n' + '\n'.join(f'- {item["text"]}' for item in attendance[:5])
    if any(word in lowered for word in ('deadline', 'due', 'assignment', 'exam', 'test', 'submit', 'submission', 'question paper')):
        matching = [item for item in context if item['kind'] in {'assignment', 'exam', 'submission'}]
        if matching:
            return 'Here is what I found:\n\n' + '\n'.join(f'- {item["text"]}' for item in matching[:8])
    return 'Based on your academic records:\n\n' + '\n'.join(f'- {item["text"]}' for item in context[:6])


def generate_teacher_insights(teacher):
    """Build grounded teaching actions from only the teacher's assigned courses."""
    active_period = AcademicPeriod.current()
    course_summary = []
    support_students = []
    teaching_actions = []
    for course in teacher.courses.all():
        students = course.students.all()
        attendance_records = AttendanceRecord.objects.filter(course=course, student__in=students)
        attendance = round(
            attendance_records.filter(present=True).count() / attendance_records.count() * 100, 1,
        ) if attendance_records.exists() else None
        assignments = Assignment.objects.filter(course=course)
        grades = AssignmentGrade.objects.filter(course=course, student__in=students)
        low_assignments = [
            f'{grade.assignment_name} ({grade.percentage:.1f}%)'
            for grade in grades if grade.percentage < 60
        ][:4]
        missing_count = sum(
            not AssignmentGrade.objects.filter(
                student=student, course=course, assignment_name__iexact=assignment.title,
            ).exists()
            for student in students
            for assignment in assignments
            if assignment.due_date < date.today()
        )
        if attendance is not None and attendance < 75:
            teaching_actions.append(f'{course.code}: attendance is {attendance}%; plan a follow-up for absent students.')
        if low_assignments:
            teaching_actions.append(f'{course.code}: reteach concepts from {", ".join(low_assignments)}.')
        if missing_count:
            teaching_actions.append(f'{course.code}: {missing_count} past-due assignment submission(s) are missing; send reminders or offer a recovery session.')
        for student in students:
            records = attendance_records.filter(student=student)
            student_attendance = round(records.filter(present=True).count() / records.count() * 100, 1) if records.exists() else None
            student_grades = grades.filter(student=student)
            student_average = round(sum(item.percentage for item in student_grades) / student_grades.count(), 1) if student_grades.exists() else None
            if (student_attendance is not None and student_attendance < 70) or (student_average is not None and student_average < 50):
                support_students.append({
                    'id': student.id,
                    'name': student.full_name,
                    'student_id': student.student_id,
                    'course': course.code,
                    'attendance': student_attendance,
                    'average': student_average,
                })
        course_summary.append({
            'code': course.code,
            'title': course.title,
            'students': students.count(),
            'attendance': attendance,
            'low_assignments': low_assignments,
            'missing_assignments': missing_count,
        })
    if not teaching_actions:
        teaching_actions.append('No urgent teaching risks found in the assigned courses. Continue monitoring attendance and returned work.')
    return {
        'course_summary': course_summary,
        'support_students': support_students[:12],
        'teaching_actions': teaching_actions[:8],
        'engine': 'Local ML + RAG',
        'period': f'{active_period.get_term_display()} - {active_period.academic_year}' if active_period else 'Current period',
    }
