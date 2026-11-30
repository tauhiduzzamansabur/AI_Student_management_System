from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from unittest.mock import patch

from .models import Student, Course, Teacher, AttendanceSession, AttendanceRecord


class FaceEnrollmentAndVerificationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='stuuser', email='stu@example.com', password='pass')
        self.student = Student.objects.create(
            student_id='S-900',
            full_name='Test Student',
            email='stu@example.com',
            phone='000',
            date_of_birth='2000-01-01',
            department='CS',
            semester=1,
            admission_date='2024-01-01',
        )
        self.client.force_login(self.user)

        # create teacher/course for sessions
        self.teacher = Teacher.objects.create(full_name='T', email='t@example.com', department='CS', phone='1')
        self.course = Course.objects.create(code='TST100', title='Test Course', department='CS', teacher=self.teacher)
        self.student.courses.add(self.course)

    @patch('accounts.views.get_face_encoding_from_bytes')
    def test_student_face_enroll_saves_encoding(self, mock_get_enc):
        mock_get_enc.return_value = ([0.1] * 128, 'test')
        img = SimpleUploadedFile('face.jpg', b'fake-image-bytes', content_type='image/jpeg')
        resp = self.client.post(reverse('student_face_enroll'), {'image': img})
        self.assertEqual(resp.status_code, 200)
        self.student.refresh_from_db()
        self.assertIsNotNone(self.student.face_encoding)
        self.assertEqual(self.student.face_encoding, [0.1] * 128)

    @patch('accounts.views.get_face_encoding_from_bytes')
    def test_student_profile_setup_accepts_captured_face_image(self, mock_get_enc):
        User = get_user_model()
        registration_user = User.objects.create_user(
            username='newstudent',
            email='newstudent@example.com',
            password='pass',
        )
        self.client.force_login(registration_user)
        mock_get_enc.return_value = ([0.2] * 128, 'test')
        img = SimpleUploadedFile('live-face-capture.jpg', b'captured-image', content_type='image/jpeg')

        response = self.client.post(reverse('student_profile_setup'), {
            'student_id': 'S-901',
            'full_name': 'New Student',
            'phone': '000',
            'date_of_birth': '2000-01-01',
            'department': 'CS',
            'semester': '1',
            'admission_date': '2024-01-01',
            'face_image': img,
        })

        self.assertEqual(response.status_code, 302)
        created_student = Student.objects.get(student_id='S-901')
        self.assertEqual(created_student.face_encoding, [0.2] * 128)

    @patch('accounts.views.get_face_encoding_from_bytes')
    def test_verify_attendance_matches_and_marks_present(self, mock_get_enc):
        # pre-enroll student encoding
        self.student.face_encoding = [0.1] * 128
        self.student.save()

        mock_get_enc.return_value = ([0.1] * 128, 'test')
        session = AttendanceSession.objects.create(session_id='sess-1', course=self.course, teacher=self.teacher, is_active=True)

        img = SimpleUploadedFile('capture.jpg', b'fake-image-bytes', content_type='image/jpeg')
        resp = self.client.post(reverse('verify_attendance'), {'session_id': session.session_id, 'image': img, 'liveness': '1'})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(AttendanceRecord.objects.filter(student=self.student, course=self.course).exists())
        rec = AttendanceRecord.objects.get(student=self.student, course=self.course)
        self.assertTrue(rec.present)

    @patch('accounts.views.get_face_encoding_from_bytes')
    def test_verify_attendance_uses_verified_student_session(self, mock_get_enc):
        self.student.face_encoding = [0.1] * 128
        self.student.save()
        self.user.email = 'different-login-email@example.com'
        self.user.save(update_fields=['email'])
        self.client.post(
            reverse('student_verify'),
            {'student_id': self.student.student_id, 'full_name': self.student.full_name},
        )
        mock_get_enc.return_value = ([0.1] * 128, 'test')
        session = AttendanceSession.objects.create(session_id='sess-session', course=self.course, teacher=self.teacher, is_active=True)

        img = SimpleUploadedFile('capture-session.jpg', b'fake-image-bytes', content_type='image/jpeg')
        response = self.client.post(reverse('verify_attendance'), {
            'session_id': session.session_id,
            'image': img,
            'liveness': '1',
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(AttendanceRecord.objects.filter(student=self.student, course=self.course).exists())

    @patch('accounts.views.get_face_encoding_from_bytes')
    def test_verify_attendance_fails_on_mismatch(self, mock_get_enc):
        # pre-enroll student encoding
        self.student.face_encoding = [0.1] * 128
        self.student.save()

        # return a very different encoding
        mock_get_enc.return_value = ([1.0] * 128, 'test')
        session = AttendanceSession.objects.create(session_id='sess-2', course=self.course, teacher=self.teacher, is_active=True)

        img = SimpleUploadedFile('capture2.jpg', b'fake-image-bytes', content_type='image/jpeg')
        resp = self.client.post(reverse('verify_attendance'), {'session_id': session.session_id, 'image': img, 'liveness': '1'})
        self.assertEqual(resp.status_code, 403)
        record = AttendanceRecord.objects.get(student=self.student, course=self.course)
        self.assertFalse(record.present)

    @patch('accounts.views.get_face_encoding_from_bytes')
    def test_opencv_fallback_cannot_mark_attendance_present(self, mock_get_enc):
        self.student.face_encoding = [0.1] * 4096
        self.student.save()
        mock_get_enc.return_value = ([0.1] * 4096, 'opencv_haar')
        session = AttendanceSession.objects.create(
            session_id='sess-opencv', course=self.course, teacher=self.teacher, is_active=True,
        )

        img = SimpleUploadedFile('opencv-capture.jpg', b'fake-image-bytes', content_type='image/jpeg')
        response = self.client.post(reverse('verify_attendance'), {
            'session_id': session.session_id, 'image': img, 'liveness': '1',
        })

        self.assertEqual(response.status_code, 403)
        self.assertFalse(AttendanceRecord.objects.get(student=self.student, course=self.course).present)

    def test_ending_session_marks_students_who_did_not_attend_absent(self):
        # Closing the session must finalize both the student who missed verification and the full roster.
        teacher_user = get_user_model().objects.create_user(
            username='teacher-session', email=self.teacher.email, password='pass', is_staff=True,
        )
        self.client.force_login(teacher_user)
        second_student = Student.objects.create(
            student_id='S-902', full_name='Absent Student', email='absent@example.com',
            phone='001', date_of_birth='2000-01-01', department='CS', semester=1,
            admission_date='2024-01-01',
        )
        second_student.courses.add(self.course)
        session = AttendanceSession.objects.create(
            session_id='sess-close', course=self.course, teacher=self.teacher, is_active=True,
        )

        response = self.client.post(reverse('end_attendance_session', args=[session.session_id]))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(AttendanceRecord.objects.get(student=self.student, course=self.course).present)
        self.assertFalse(AttendanceRecord.objects.get(student=second_student, course=self.course).present)

    def test_attendance_session_status_returns_current_student_status(self):
        session = AttendanceSession.objects.create(
            session_id='sess-status', course=self.course, teacher=self.teacher, is_active=True,
        )
        AttendanceRecord.objects.create(
            student=self.student,
            course=self.course,
            date=session.start_time.date(),
            present=True,
        )

        response = self.client.get(reverse('attendance_session_status', args=[session.session_id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['course_id'], self.course.id)
        self.assertEqual(response.json()['rows'][0]['status'], 'Present')

    def test_session_creation_initializes_absent_record_before_student_logs_in(self):
        teacher_user = get_user_model().objects.create_user(
            username='teacher-create', email=self.teacher.email, password='pass', is_staff=True,
        )
        self.client.force_login(teacher_user)
        session = AttendanceSession.objects.create(
            session_id='sess-created', course=self.course, teacher=self.teacher, is_active=True,
        )

        from accounts.views import _initialize_attendance_session_records
        _initialize_attendance_session_records(session)

        record = AttendanceRecord.objects.get(student=self.student, course=self.course)
        self.assertFalse(record.present)
        self.assertEqual(record.remarks, 'Waiting for face verification.')
