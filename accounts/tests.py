from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse

from .models import Assignment, AssignmentGrade, AssignmentMark, AttendanceRecord, AttendanceSession, Course, CourseResult, ExamResult, OnlineClass, PaperDrawing, Student, Teacher, Submission


class OnlineClassAccessTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.teacher_user = User.objects.create_superuser(
            username='class_teacher', email='class_teacher@example.com', password='password123'
        )
        self.teacher = Teacher.objects.create(
            full_name='Class Teacher', email='class_teacher@example.com', department='Science', phone='1234567890'
        )
        self.course = Course.objects.create(code='CLS101', title='Online Class', department='Science', teacher=self.teacher)
        now = timezone.now()
        self.online_class = OnlineClass.objects.create(
            title='Scheduled class', course=self.course, teacher=self.teacher,
            scheduled_start=now + timedelta(hours=1), scheduled_end=now + timedelta(hours=2)
        )
        self.client.force_login(self.teacher_user)

    def test_teacher_cannot_start_class_before_scheduled_time(self):
        response = self.client.post(reverse('online_class_room', kwargs={'class_id': self.online_class.id}), {'action': 'start'})

        self.online_class.refresh_from_db()
        self.assertRedirects(response, reverse('online_class_room', kwargs={'class_id': self.online_class.id}))
        self.assertFalse(self.online_class.is_live)

    def test_teacher_sees_start_button_disabled_before_scheduled_time(self):
        response = self.client.get(reverse('online_class_room', kwargs={'class_id': self.online_class.id}))

        self.assertContains(response, 'Camera and class access will open')
        self.assertContains(response, 'disabled')
        self.assertNotContains(response, 'id="share-screen"')

    def test_active_class_shows_participant_media_controls(self):
        now = timezone.now()
        self.online_class.scheduled_start = now - timedelta(minutes=5)
        self.online_class.scheduled_end = now + timedelta(minutes=55)
        self.online_class.is_live = True
        self.online_class.save(update_fields=['scheduled_start', 'scheduled_end', 'is_live'])

        response = self.client.get(reverse('online_class_room', kwargs={'class_id': self.online_class.id}))

        self.assertContains(response, 'id="toggle-mute"')
        self.assertContains(response, 'id="toggle-camera"')
        self.assertContains(response, 'Share screen')

    def test_assigned_teacher_can_upload_and_access_recording(self):
        recording = SimpleUploadedFile('class.webm', b'video-bytes', content_type='video/webm')

        response = self.client.post(
            reverse('online_class_recording', kwargs={'class_id': self.online_class.id}),
            {'recording': recording},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'success')
        self.online_class.refresh_from_db()
        self.assertTrue(self.online_class.recording)

        response = self.client.get(
            reverse('online_class_recording', kwargs={'class_id': self.online_class.id}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('class_recordings/', response.url)

    def test_enrolled_student_can_view_but_not_upload_recording(self):
        User = get_user_model()
        student_user = User.objects.create_user(
            username='recording_student', email='recording_student@example.com', password='password123'
        )
        student = Student.objects.create(
            student_id='REC-101',
            full_name='Recording Student',
            email=student_user.email,
            phone='1234567890',
            date_of_birth='2002-01-01',
            department='Science',
            semester=2,
            admission_date='2024-01-01',
        )
        student.courses.add(self.course)
        self.online_class.recording = SimpleUploadedFile('class.webm', b'video-bytes', content_type='video/webm')
        self.online_class.save(update_fields=['recording'])
        student_user.email = 'different-login-email@example.com'
        student_user.save(update_fields=['email'])
        self.client.force_login(student_user)
        self.client.post(
            reverse('student_verify'),
            {'student_id': student.student_id, 'full_name': student.full_name},
        )

        response = self.client.get(
            reverse('online_class_recording', kwargs={'class_id': self.online_class.id}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('class_recordings/', response.url)

        response = self.client.post(
            reverse('online_class_recording', kwargs={'class_id': self.online_class.id}),
            {'recording': SimpleUploadedFile('replacement.webm', b'new-video', content_type='video/webm')},
        )
        self.assertEqual(response.status_code, 403)


class AddStudentViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='password123',
        )
        self.client.force_login(self.admin_user)

    def test_add_student_creates_student_with_required_fields(self):
        response = self.client.post(
            reverse('add_student'),
            {
                'student_id': 'S-101',
                'full_name': 'John Doe',
                'email': 'john@example.com',
                'phone': '12345678901',
                'date_of_birth': '2000-01-01',
                'department': 'Computer Science',
                'semester': '2',
                'admission_date': '2024-01-01',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('home'))
        self.assertTrue(Student.objects.filter(student_id='S-101').exists())


class LoginPageTests(TestCase):
    def test_login_page_is_available(self):
        response = self.client.get(reverse('login'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'login.html')


class StudentValidationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='password123',
        )
        self.client.force_login(self.admin_user)

    def test_add_student_rejects_invalid_email(self):
        response = self.client.post(
            reverse('add_student'),
            {
                'student_id': 'S-102',
                'full_name': 'Jane Doe',
                'email': 'not-an-email',
                'phone': '12345678901',
                'date_of_birth': '2001-01-01',
                'department': 'Mathematics',
                'semester': '3',
                'admission_date': '2024-02-01',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please enter a valid email address')
        self.assertFalse(Student.objects.filter(student_id='S-102').exists())

    def test_add_student_rejects_common_domain_typos(self):
        response = self.client.post(
            reverse('add_student'),
            {
                'student_id': 'S-103',
                'full_name': 'Jane Doe',
                'email': 'jane@gmil.com',
                'phone': '12345678901',
                'date_of_birth': '2001-01-01',
                'department': 'Mathematics',
                'semester': '3',
                'admission_date': '2024-02-01',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please enter a valid email address')
        self.assertFalse(Student.objects.filter(student_id='S-103').exists())


class StudentSubmissionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.student_user = User.objects.create_user(
            username='student2',
            email='student2@example.com',
            password='password123',
        )
        self.student_profile = Student.objects.create(
            student_id='S-300',
            full_name='Bob White',
            email='student2@example.com',
            phone='12345678901',
            date_of_birth='2001-01-01',
            department='Computer Science',
            semester=4,
            admission_date='2024-01-01',
        )
        self.course = Course.objects.create(
            code='CS102',
            title='Databases',
            department='Computer Science',
            section='B',
        )
        self.student_profile.courses.add(self.course)
        self.client.force_login(self.student_user)

    def test_student_can_upload_assignment_submission(self):
        uploaded_file = SimpleUploadedFile('assignment.docx', b'doc-bytes', content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        response = self.client.post(
            reverse('student_submissions'),
            {
                'course_id': self.course.id,
                'submission_type': 'assignment',
                'title': 'Database Assignment',
                'uploaded_file': uploaded_file,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Submission.objects.filter(student=self.student_profile, course=self.course, submission_type='assignment').exists())

    def test_student_can_open_own_submission_review(self):
        submission = Submission.objects.create(
            student=self.student_profile,
            course=self.course,
            submission_type='assignment',
            title='Reviewed Database Work',
            uploaded_file=SimpleUploadedFile('reviewed.pdf', b'pdf-bytes', content_type='application/pdf'),
        )
        AssignmentMark.objects.create(
            submission=submission,
            marks=9,
            is_correct=True,
            feedback='Well done.',
        )

        response = self.client.get(reverse('submission_review', kwargs={'submission_id': submission.id}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reviewed Database Work')
        self.assertContains(response, 'Well done.')
        self.assertContains(response, 'Open original file separately')


class StudentAcademicReportTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.student_user = User.objects.create_user(
            username='report_student',
            email='report@example.com',
            password='password123',
        )
        self.student = Student.objects.create(
            student_id='S-400',
            full_name='Report Student',
            email='report@example.com',
            phone='12345678901',
            date_of_birth='2001-01-01',
            department='Computer Science',
            semester=4,
            admission_date='2024-01-01',
        )
        self.course = Course.objects.create(
            code='CS400',
            title='Academic Reporting',
            department='Computer Science',
            section='A',
        )
        self.student.courses.add(self.course)
        self.client.force_login(self.student_user)
        self.client.session['verified_student_id'] = self.student.id
        self.client.session.save()

    def test_academic_report_renders_student_records(self):
        CourseResult.objects.create(
            student=self.student,
            course=self.course,
            semester=4,
            marks_obtained=85,
            total_marks=100,
            grade_letter='A',
        )
        response = self.client.get(reverse('student_academic_report'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'student_academic_report.html')
        self.assertContains(response, 'Current Semester Result')
        self.assertContains(response, '1/1 courses')
        self.assertContains(response, 'CGPA 4.00 / 4.00')
        self.assertContains(response, 'A')

    def test_student_report_uses_exam_results_when_course_result_is_missing(self):
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.course,
            date='2026-09-01',
            present=True,
        )
        AssignmentGrade.objects.create(
            student=self.student,
            course=self.course,
            assignment_name='Project',
            score=80,
            max_score=100,
            date='2026-09-01',
        )
        ExamResult.objects.create(
            student=self.student,
            course=self.course,
            exam_type='mid_term',
            marks_obtained=70,
            total_marks=100,
            grade_letter='B',
        )
        ExamResult.objects.create(
            student=self.student,
            course=self.course,
            exam_type='final_term',
            marks_obtained=80,
            total_marks=100,
            grade_letter='A',
        )

        response = self.client.get(reverse('student_academic_report'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cgpa'], 3.7)
        self.assertContains(response, 'A')

    def test_student_report_uses_grade_scale_for_cgpa_mapping(self):
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.course,
            date='2026-09-01',
            present=True,
        )
        AssignmentGrade.objects.create(
            student=self.student,
            course=self.course,
            assignment_name='Project',
            score=80,
            max_score=100,
            date='2026-09-01',
        )
        ExamResult.objects.create(
            student=self.student,
            course=self.course,
            exam_type='mid_term',
            marks_obtained=70,
            total_marks=100,
            grade_letter='A',
        )
        ExamResult.objects.create(
            student=self.student,
            course=self.course,
            exam_type='final_term',
            marks_obtained=80,
            total_marks=100,
            grade_letter='A+',
        )

        response = self.client.get(reverse('student_academic_report'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cgpa'], 3.7)
        self.assertContains(response, 'CGPA 3.70 / 4.00')
        self.assertContains(response, 'A')

    def test_student_dashboard_renders_enrolled_course_title(self):
        self.client.post(
            reverse('student_verify'),
            {'student_id': self.student.student_id, 'full_name': self.student.full_name},
        )
        response = self.client.get(reverse('student_portal'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Academic Reporting')

    def test_student_dashboard_shows_upcoming_assignment_notification(self):
        Assignment.objects.create(
            course=self.course,
            title='Upcoming Report',
            description='Prepare the report',
            due_date='2099-01-15',
        )
        self.client.post(
            reverse('student_verify'),
            {'student_id': self.student.student_id, 'full_name': self.student.full_name},
        )

        response = self.client.get(reverse('home'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Upcoming Assignments')
        self.assertContains(response, 'Upcoming Report')

    def test_student_can_start_configured_live_attendance_session(self):
        self.course.attendance_start_time = time(0, 0)
        self.course.attendance_end_time = time(23, 59)
        self.course.teacher = Teacher.objects.create(
            full_name='Attendance Teacher',
            email='attendance-teacher@example.com',
            department='Computer Science',
            phone='12345678903',
        )
        self.course.save()

        response = self.client.post(
            reverse('start_scheduled_attendance'),
            {'course_id': self.course.id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'success')
        self.assertTrue(AttendanceSession.objects.filter(course=self.course, is_active=True).exists())

    def test_project_chatbot_searches_course_names(self):
        response = self.client.get(reverse('project_chatbot'), {'q': 'Academic Reporting'})

        self.assertEqual(response.status_code, 200)
        self.assertIn('Academic Reporting', response.json()['answer'])

    def test_project_chatbot_lists_students_from_other_course(self):
        other_student = Student.objects.create(
            student_id='S-401',
            full_name='Other Student',
            email='other@example.com',
            phone='12345678902',
            date_of_birth='2002-02-02',
            department='Computer Science',
            semester=3,
            admission_date='2025-01-01',
        )
        other_student.courses.add(self.course)

        response = self.client.get(reverse('project_chatbot'), {'q': 'who is taking CS400?'})

        self.assertEqual(response.status_code, 200)
        self.assertIn('Class rosters are private', response.json()['answer'])

    def test_project_chatbot_uses_verified_student_for_attendance(self):
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.course,
            date='2026-09-01',
            present=True,
        )
        self.student_user.email = 'different-account-email@example.com'
        self.student_user.save(update_fields=['email'])
        self.client.post(
            reverse('student_verify'),
            {'student_id': self.student.student_id, 'full_name': self.student.full_name},
        )
        self.assertEqual(self.client.session.get('verified_student_id'), self.student.id)

        response = self.client.get(reverse('project_chatbot'), {'q': 'my attendance'})

        self.assertEqual(response.status_code, 200)
        self.assertIn('100.0%', response.json()['answer'])

    def test_project_chatbot_understands_attendence_typo(self):
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.course,
            date='2026-09-01',
            present=True,
        )

        response = self.client.get(reverse('project_chatbot'), {'q': 'I am asking you about attendence'})

        self.assertIn('Your attendance is', response.json()['answer'])

    def test_project_chatbot_returns_deadlines_and_help(self):
        Assignment.objects.create(
            course=self.course,
            title='Report Planning',
            description='Prepare a report plan',
            due_date='2099-01-15',
        )

        deadline_response = self.client.get(reverse('project_chatbot'), {'q': 'upcoming assignments'})
        help_response = self.client.get(reverse('project_chatbot'), {'q': 'help'})

        self.assertIn('Report Planning', deadline_response.json()['answer'])
        self.assertIn('search courses', help_response.json()['answer'])

    def test_project_chatbot_rejects_oversized_questions(self):
        response = self.client.get(reverse('project_chatbot'), {'q': 'x' * 501})

        self.assertEqual(response.status_code, 400)


class TeacherAttendanceAndResultTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.teacher_user = User.objects.create_user(
            username='teacher',
            email='teacher@example.com',
            password='password123',
            is_staff=True,
        )
        self.teacher_profile = Teacher.objects.create(
            full_name='Dr. Smith',
            email='teacher@example.com',
            department='Computer Science',
            phone='12345678901',
        )
        self.student = Student.objects.create(
            student_id='S-200',
            full_name='Alice Brown',
            email='alice@example.com',
            phone='12345678901',
            date_of_birth='2002-01-01',
            department='Computer Science',
            semester=3,
            admission_date='2024-01-01',
        )
        self.course = Course.objects.create(
            code='CS101',
            title='Algorithms',
            department='Computer Science',
            teacher=self.teacher_profile,
            section='A',
        )
        self.student.courses.add(self.course)
        self.client.force_login(self.teacher_user)

    def test_teacher_chatbot_answers_teaching_queries(self):
        Assignment.objects.create(
            course=self.course,
            title='Algorithms Project',
            description='Course project',
            due_date='2099-02-01',
        )
        AssignmentGrade.objects.create(
            student=self.student,
            course=self.course,
            assignment_name='Algorithms Project',
            score=80,
            max_score=100,
            date='2026-09-01',
            due_date='2099-02-01',
            teacher=self.teacher_profile,
        )
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.course,
            date='2026-09-02',
            present=True,
        )

        roster = self.client.get(reverse('project_chatbot'), {'q': 'who is taking CS101'})
        attendance = self.client.get(reverse('project_chatbot'), {'q': 'show attendance for CS101'})
        marks = self.client.get(reverse('project_chatbot'), {'q': 'show marks for CS101'})
        deadlines = self.client.get(reverse('project_chatbot'), {'q': 'upcoming assignments for CS101'})
        performance = self.client.get(reverse('project_chatbot'), {'q': 'show student performance for CS101'})
        student_list = self.client.get(reverse('project_chatbot'), {'q': 'my student list'})

        self.assertIn('Alice Brown (S-200)', roster.json()['answer'])
        self.assertIn('100.0%', attendance.json()['answer'])
        self.assertIn('assignment average 80.0%', marks.json()['answer'])
        self.assertIn('Algorithms Project', deadlines.json()['answer'])
        self.assertIn('Alice Brown (S-200) - marks 80.0%, attendance 100.0%', performance.json()['answer'])
        self.assertIn('Alice Brown (S-200)', student_list.json()['answer'])

    def test_teacher_can_open_assigned_student_profile(self):
        response = self.client.get(reverse('teacher_student_profile', kwargs={'student_id': self.student.id}))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'teacher_student_profile.html')
        self.assertContains(response, 'Alice Brown')

    def test_teacher_chatbot_rejects_unassigned_course_details(self):
        other_course = Course.objects.create(
            code='CS999',
            title='Other Course',
            department='Computer Science',
            section='B',
        )

        response = self.client.get(reverse('project_chatbot'), {'q': 'show attendance for CS999'})

        self.assertIn('not assigned to you', response.json()['answer'])

    def test_teacher_can_submit_attendance_and_course_results(self):
        attendance_response = self.client.post(
            reverse('teacher_attendance'),
            {
                'course_id': self.course.id,
                'date': '2026-07-14',
                'student_ids': [self.student.id],
                'present': ['on'],
                'remarks': ['Punctual'],
            },
        )

        self.assertEqual(attendance_response.status_code, 302)
        self.assertTrue(AttendanceRecord.objects.filter(student=self.student, course=self.course).exists())

        result_response = self.client.post(
            reverse('teacher_results'),
            {
                'course_id': self.course.id,
                'semester': '3',
                'student_ids': [self.student.id],
                'marks_obtained': ['88'],
                'total_marks': ['100'],
                'grade_letter': ['A'],
                'remarks': ['Excellent'],
            },
        )

        self.assertEqual(result_response.status_code, 302)
        self.assertTrue(CourseResult.objects.filter(student=self.student, course=self.course).exists())

    def test_teacher_can_upload_assignment_marks_with_attachment(self):
        uploaded_file = SimpleUploadedFile('assignment.pdf', b'file-bytes', content_type='application/pdf')
        response = self.client.post(
            reverse('teacher_assignments'),
            {
                'course_id': self.course.id,
                'assignment_name': 'Midterm Project',
                'date': '2026-07-14',
                'student_ids': [self.student.id],
                'score': ['90'],
                'max_score': ['100'],
                'attachment': uploaded_file,
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(AssignmentGrade.objects.filter(student=self.student, course=self.course).exists())
        assignment = AssignmentGrade.objects.get(student=self.student, course=self.course)
        self.assertTrue(assignment.attachment)

    def test_teacher_forms_filter_students_by_selected_section(self):
        other_course = Course.objects.create(
            code='CS102',
            title='Data Structures',
            department='Computer Science',
            teacher=self.teacher_profile,
            section='B',
        )
        other_student = Student.objects.create(
            student_id='S-201',
            full_name='Bob Green',
            email='bob@example.com',
            phone='12345678902',
            date_of_birth='2001-02-02',
            department='Computer Science',
            semester=4,
            admission_date='2024-01-01',
        )
        other_student.courses.add(other_course)

        response = self.client.post(
            reverse('teacher_attendance'),
            {
                'course_id': self.course.id,
                'section': 'B',
                'date': '2026-07-14',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['students'], [])


class TeacherCourseAccessAndAssignmentTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.teacher_user = User.objects.create_user(
            username='teacher2',
            email='teacher2@example.com',
            password='password123',
            is_staff=True,
        )
        self.teacher_profile = Teacher.objects.create(
            full_name='Dr. Brown',
            email='teacher2@example.com',
            department='Computer Science',
            phone='12345678901',
        )
        self.assigned_course = Course.objects.create(
            code='CS201',
            title='Operating Systems',
            department='Computer Science',
            teacher=self.teacher_profile,
            section='A',
        )
        self.other_course = Course.objects.create(
            code='CS202',
            title='Networking',
            department='Computer Science',
            teacher=None,
            section='B',
        )
        self.student = Student.objects.create(
            student_id='S-400',
            full_name='Nina White',
            email='nina@example.com',
            phone='12345678903',
            date_of_birth='2003-01-01',
            department='Computer Science',
            semester=4,
            admission_date='2024-01-01',
        )
        self.student.courses.add(self.assigned_course)
        self.client.force_login(self.teacher_user)

    def test_teacher_dashboard_only_shows_assigned_courses(self):
        response = self.client.get(reverse('home'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.assigned_course.title)
        self.assertNotContains(response, self.other_course.title)

    def test_teacher_can_create_assignment_and_link_student_submission(self):
        response = self.client.post(
            reverse('teacher_assignments'),
            {
                'action': 'create_assignment',
                'course_id': self.assigned_course.id,
                'title': 'Midterm Project',
                'description': 'Solve the given problems.',
                'due_date': '2026-08-10',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(Assignment.objects.filter(course=self.assigned_course, title='Midterm Project').exists())

        assignment = Assignment.objects.get(course=self.assigned_course, title='Midterm Project')
        submission_response = self.client.post(
            reverse('student_submissions'),
            {
                'course_id': self.assigned_course.id,
                'submission_type': 'assignment',
                'title': 'Midterm Project',
                'assignment_id': assignment.id,
                'uploaded_file': SimpleUploadedFile('solution.pdf', b'pdf-bytes', content_type='application/pdf'),
            },
        )

        self.assertEqual(submission_response.status_code, 302)
        self.assertTrue(Submission.objects.filter(student=self.student, course=self.assigned_course, assignment=assignment).exists())

    def test_teacher_can_mark_assignment_submission(self):
        submission = Submission.objects.create(
            student=self.student,
            course=self.assigned_course,
            submission_type='assignment',
            title='Operating Systems Work',
            uploaded_file=SimpleUploadedFile('work.pdf', b'pdf-bytes', content_type='application/pdf'),
        )

        response = self.client.post(reverse('teacher_assignments'), {
            'action': 'mark_submission',
            'course_id': self.assigned_course.id,
            'submission_id': submission.id,
            'marks': '8',
            'max_marks': '10',
            'is_correct': 'correct',
            'feedback': 'Good work.',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(submission.assignment_mark.marks, 8)
        self.assertTrue(submission.assignment_mark.is_correct)
        self.assertEqual(submission.assignment_grade.percentage, 80)

    def test_teacher_exam_form_only_shows_mid_and_final_exam_types(self):
        response = self.client.get(reverse('teacher_exams'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Mid Term')
        self.assertContains(response, 'Final Term')
        self.assertNotContains(response, 'Semester')

    def test_teacher_can_open_submission_review(self):
        submission = Submission.objects.create(
            student=self.student,
            course=self.assigned_course,
            submission_type='assignment',
            title='Online Review Work',
            uploaded_file=SimpleUploadedFile('online-review.pdf', b'pdf-bytes', content_type='application/pdf'),
        )

        response = self.client.get(reverse('submission_review', kwargs={'submission_id': submission.id}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Online Review Work')
        self.assertContains(response, 'Open original file separately')

    def test_teacher_drawing_is_visible_to_student(self):
        submission = Submission.objects.create(
            student=self.student,
            course=self.assigned_course,
            submission_type='assignment',
            title='Annotated Work',
            uploaded_file=SimpleUploadedFile('annotated.pdf', b'pdf-bytes', content_type='application/pdf'),
        )
        response = self.client.post(reverse('submission_review', kwargs={'submission_id': submission.id}), {
            'action': 'save_drawing',
            'strokes': '[[{"x": 0.2, "y": 0.3}, {"x": 0.4, "y": 0.5}]]',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(PaperDrawing.objects.get(submission=submission).strokes[0][1]['x'], 0.4)

        student_user = get_user_model().objects.create_user(
            username='annotated_student',
            email=self.student.email,
            password='password123',
        )
        self.client.force_login(student_user)
        response = self.client.get(reverse('submission_review', kwargs={'submission_id': submission.id}))
        self.assertContains(response, 'paper-drawing')

    def test_teacher_answer_sheet_mark_updates_weighted_exam_result(self):
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.assigned_course,
            date='2026-09-01',
            present=True,
        )
        AssignmentGrade.objects.create(
            student=self.student,
            course=self.assigned_course,
            assignment_name='Coursework',
            score=100,
            max_score=100,
            date='2026-09-01',
        )

        mid_submission = Submission.objects.create(
            student=self.student,
            course=self.assigned_course,
            submission_type='answer_sheet',
            title='Mid Term Answer Sheet',
            uploaded_file=SimpleUploadedFile('mid.pdf', b'pdf-bytes', content_type='application/pdf'),
        )
        final_submission = Submission.objects.create(
            student=self.student,
            course=self.assigned_course,
            submission_type='answer_sheet',
            title='Final Term Answer Sheet',
            uploaded_file=SimpleUploadedFile('final.pdf', b'pdf-bytes', content_type='application/pdf'),
        )

        self.client.post(reverse('teacher_assignments'), {
            'action': 'mark_submission',
            'course_id': self.assigned_course.id,
            'submission_id': mid_submission.id,
            'marks': '80',
            'max_marks': '100',
            'exam_type': 'mid_term',
            'is_correct': 'wrong',
            'feedback': 'Review question 4.',
        })
        self.client.post(reverse('teacher_assignments'), {
            'action': 'mark_submission',
            'course_id': self.assigned_course.id,
            'submission_id': final_submission.id,
            'marks': '90',
            'max_marks': '100',
            'exam_type': 'final_term',
            'is_correct': 'correct',
            'feedback': 'Strong final answer.',
        })

        mid_result = ExamResult.objects.get(student=self.student, course=self.assigned_course, exam_type='mid_term')
        final_result = ExamResult.objects.get(student=self.student, course=self.assigned_course, exam_type='final_term')
        self.assertEqual(mid_result.weighted_percentage, 52.0)
        self.assertEqual(final_result.weighted_percentage, 56.0)
        self.assertEqual(final_result.grade_letter, 'C')
        self.assertEqual(final_result.calculated_grade, 'C')
        self.assertFalse(mid_submission.assignment_mark.is_correct)


class CourseAdminTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username='admin2',
            email='admin2@example.com',
            password='password123',
        )
        self.client.force_login(self.admin_user)
        self.course = Course.objects.create(
            code='TST100',
            title='Testing Course',
            department='Testing',
            section='X',
        )

    def test_edit_course_changes_values(self):
        response = self.client.post(
            reverse('edit_course', args=[self.course.id]),
            {
                'code': 'TST200',
                'title': 'Updated Course',
                'department': 'QA',
                'section': 'Y',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.course.refresh_from_db()
        self.assertEqual(self.course.code, 'TST200')
        self.assertEqual(self.course.title, 'Updated Course')
        self.assertEqual(self.course.department, 'QA')
        self.assertEqual(self.course.section, 'Y')

    def test_edit_course_assigns_teacher(self):
        teacher = Teacher.objects.create(
            full_name='Dr. Lee',
            email='lee@example.com',
            department='Computer Science',
            phone='12345678909',
        )

        response = self.client.post(
            reverse('edit_course', args=[self.course.id]),
            {
                'code': self.course.code,
                'title': self.course.title,
                'department': self.course.department,
                'section': self.course.section,
                'teacher_id': teacher.id,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.course.refresh_from_db()
        self.assertEqual(self.course.teacher, teacher)

    def test_delete_course_removes_record(self):
        response = self.client.post(
            reverse('delete_course', args=[self.course.id]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Course.objects.filter(id=self.course.id).exists())


class CoursePermissionsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.superuser = User.objects.create_superuser(username='su', email='su@example.com', password='pw')
        self.normal_user = User.objects.create_user(username='nu', email='nu@example.com', password='pw')
        self.client.force_login(self.superuser)
        # ensure perms exist
        from django.contrib.contenttypes.models import ContentType
        from django.contrib.auth.models import Permission, Group
        ct = ContentType.objects.get_for_model(Course)
        self.perm_add = Permission.objects.get(content_type=ct, codename='add_course')
        self.perm_change = Permission.objects.get(content_type=ct, codename='change_course')
        self.perm_delete = Permission.objects.get(content_type=ct, codename='delete_course')
        self.perm_view = Permission.objects.get(content_type=ct, codename='view_course')
        self.group = Group.objects.create(name='editors')

    def test_export_courses_csv(self):
        # create some courses
        Course.objects.create(code='C1', title='One', department='D1')
        Course.objects.create(code='C2', title='Two', department='D2')
        # superuser logged in from setUp
        resp = self.client.get(reverse('export_courses_csv'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'text/csv')
        content = resp.content.decode('utf-8')
        self.assertIn('code,title,department,section', content.splitlines()[0])

    def test_import_courses_csv_creates_and_updates(self):
        csv_data = 'code,title,department,section\nC3,Three,D3,A\nC1,OneNew,D1,B\n'
        resp = self.client.post(reverse('import_courses_csv'), {'csv_file': SimpleUploadedFile('courses.csv', csv_data.encode('utf-8'))})
        self.assertEqual(resp.status_code, 302)
        # check created
        self.assertTrue(Course.objects.filter(code='C3').exists())
        # check updated or created for C1
        self.assertTrue(Course.objects.filter(code='C1').exists())

    def test_group_perms_api_returns_assigned(self):
        # assign change and view to group
        self.group.permissions.add(self.perm_change)
        self.group.permissions.add(self.perm_view)
        url = reverse('group_course_perms', args=[self.group.id])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('perms', data)
        self.assertIn('change_course', data['perms'])
        self.assertIn('view_course', data['perms'])

    def test_manage_permissions_post_updates_group(self):
        url = reverse('manage_course_permissions')
        resp = self.client.post(url, {'group_id': self.group.id, 'perms': ['add_course', 'view_course']})
        self.assertEqual(resp.status_code, 302)
        self.group.refresh_from_db()
        codenames = set(p.codename for p in self.group.permissions.filter(content_type__model='course'))
        self.assertIn('add_course', codenames)
        self.assertIn('view_course', codenames)

    def test_course_list_api_forbidden_without_view_perm(self):
        # login as normal user without view permission
        self.client.force_login(self.normal_user)
        resp = self.client.get(reverse('api_courses'))
        self.assertEqual(resp.status_code, 403)
