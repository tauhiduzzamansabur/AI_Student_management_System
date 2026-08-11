from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Assignment, AssignmentGrade, AssignmentMark, AttendanceRecord, Course, CourseResult, Student, Teacher, Submission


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
