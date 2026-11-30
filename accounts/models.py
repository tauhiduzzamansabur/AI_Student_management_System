# Database schema for users, courses, attendance, online classes, submissions,
# grading, academic periods, and face-verification audit records.
import uuid

from django.db import models
from django.utils import timezone


class Institution(models.Model):
    name = models.CharField(max_length=150)
    address = models.TextField()
    website = models.URLField(blank=True, null=True)

    def __str__(self):
        return self.name


class Teacher(models.Model):
    full_name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=50)
    phone = models.CharField(max_length=15)

    def __str__(self):
        return self.full_name


class Course(models.Model):
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=150)
    department = models.CharField(max_length=50)
    section = models.CharField(max_length=20, blank=True, default='')
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, related_name='courses')
    semester_start_date = models.DateField(null=True, blank=True)
    semester_end_date = models.DateField(null=True, blank=True)
    attendance_start_time = models.TimeField(null=True, blank=True)
    attendance_end_time = models.TimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.code} - {self.title}"


class Student(models.Model):
    TERM_CHOICES = (
        ('summer', 'Summer'),
        ('fall', 'Fall'),
    )
    student_id = models.CharField(max_length=20, unique=True)
    full_name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=15)
    date_of_birth = models.DateField()
    department = models.CharField(max_length=50)
    semester = models.PositiveIntegerField()
    term = models.CharField(max_length=10, choices=TERM_CHOICES, default='fall')
    admission_date = models.DateField()
    institution = models.ForeignKey(
        Institution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='students'
    )
    courses = models.ManyToManyField(Course, blank=True, related_name='students')
    # Use FileField to avoid a hard dependency on Pillow at runtime for ImageField
    face_image = models.FileField(upload_to='student_faces/', null=True, blank=True)
    face_encoding = models.JSONField(null=True, blank=True)
    face_image_left = models.FileField(upload_to='student_faces/', null=True, blank=True)
    face_encoding_left = models.JSONField(null=True, blank=True)
    face_image_right = models.FileField(upload_to='student_faces/', null=True, blank=True)
    face_encoding_right = models.JSONField(null=True, blank=True)

    def __str__(self):
        return f"{self.student_id} - {self.full_name}"


def current_academic_year():
    return timezone.now().year


class AcademicPeriod(models.Model):
    TERM_CHOICES = Student.TERM_CHOICES
    academic_year = models.PositiveIntegerField(default=current_academic_year)
    semester = models.PositiveIntegerField()
    term = models.CharField(max_length=10, choices=TERM_CHOICES, default='fall')
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=False)

    class Meta:
        ordering = ['-academic_year', '-semester', 'term']

    def __str__(self):
        return f"{self.get_term_display()} - {self.academic_year} (Semester {self.semester})"

    def save(self, *args, **kwargs):
        if self.is_active:
            AcademicPeriod.objects.exclude(pk=self.pk).update(is_active=False)
        super().save(*args, **kwargs)

    @classmethod
    def current(cls):
        return cls.objects.filter(is_active=True).first()


class AcademicEnrollment(models.Model):
    student = models.ForeignKey('Student', on_delete=models.CASCADE, related_name='academic_enrollments')
    course = models.ForeignKey('Course', on_delete=models.CASCADE, related_name='academic_enrollments')
    academic_period = models.ForeignKey(AcademicPeriod, on_delete=models.CASCADE, related_name='enrollments')
    enrolled_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('student', 'course', 'academic_period'), name='unique_period_enrollment'),
        ]


class AttendanceRecord(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='attendance_records')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='attendance_records')
    academic_period = models.ForeignKey('AcademicPeriod', on_delete=models.SET_NULL, null=True, blank=True, related_name='attendance_records')
    date = models.DateField()
    present = models.BooleanField(default=True)
    attendance_method = models.CharField(max_length=30, default='manual')
    remarks = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ('student', 'course', 'date')
        ordering = ['-date']

    def save(self, *args, **kwargs):
        if self.academic_period_id is None:
            self.academic_period = AcademicPeriod.current()
        super().save(*args, **kwargs)

    def __str__(self):
        status = 'Present' if self.present else 'Absent'
        return f"{self.student.student_id} - {self.course.code} - {self.date} {status}"


class AttendanceSession(models.Model):
    session_id = models.CharField(max_length=100, unique=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='attendance_sessions')
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, related_name='attendance_sessions')
    start_time = models.DateTimeField(auto_now_add=True)
    end_time = models.DateTimeField(null=True, blank=True)
    scheduled_start = models.DateTimeField(null=True, blank=True)
    scheduled_end = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    allowed_until_minutes = models.PositiveIntegerField(default=15)

    def __str__(self):
        return f"{self.session_id} - {self.course.code}"

    @property
    def attendance_is_open(self):
        now = timezone.now()
        if self.scheduled_start and now < self.scheduled_start:
            return False
        if self.scheduled_end and now > self.scheduled_end:
            return False
        return self.is_active


class OnlineClass(models.Model):
    title = models.CharField(max_length=200)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='online_classes')
    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name='online_classes')
    scheduled_start = models.DateTimeField()
    scheduled_end = models.DateTimeField()
    meeting_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    is_live = models.BooleanField(default=False)
    recording = models.FileField(upload_to='class_recordings/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['scheduled_start']

    def __str__(self):
        return f"{self.course.code} - {self.title}"

    @property
    def is_joinable(self):
        now = timezone.now()
        return self.scheduled_start <= now <= self.scheduled_end and self.is_live


class AssignmentGrade(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='grades')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='grades')
    academic_period = models.ForeignKey('AcademicPeriod', on_delete=models.SET_NULL, null=True, blank=True, related_name='assignment_grades')
    assignment_name = models.CharField(max_length=150)
    score = models.FloatField()
    max_score = models.FloatField(default=100.0)
    date = models.DateField()
    due_date = models.DateField(blank=True, null=True)
    attachment = models.FileField(upload_to='assignments/', blank=True, null=True)
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='graded_assignments')
    submission = models.OneToOneField('Submission', on_delete=models.CASCADE, null=True, blank=True, related_name='assignment_grade')

    class Meta:
        ordering = ['-date']

    def save(self, *args, **kwargs):
        if self.academic_period_id is None:
            self.academic_period = AcademicPeriod.current()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - {self.assignment_name} ({self.score}/{self.max_score})"

    @property
    def percentage(self):
        return (self.score / self.max_score) * 100 if self.max_score else 0.0

    @property
    def grade_letter(self):
        percentage = self.percentage
        if percentage >= 80:
            return 'A+'
        if percentage >= 70:
            return 'A'
        if percentage >= 60:
            return 'B'
        if percentage >= 50:
            return 'C'
        if percentage >= 40:
            return 'D'
        return 'F'


class CourseResult(models.Model):
    TERM_CHOICES = Student.TERM_CHOICES
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='course_results')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='course_results')
    academic_year = models.PositiveIntegerField(default=current_academic_year)
    semester = models.PositiveIntegerField()
    term = models.CharField(max_length=10, choices=TERM_CHOICES, default='fall')
    marks_obtained = models.FloatField()
    total_marks = models.FloatField(default=100.0)
    grade_letter = models.CharField(max_length=5, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    entered_on = models.DateField(auto_now_add=True)
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='entered_results')

    class Meta:
        ordering = ['-entered_on']
        unique_together = ('student', 'course', 'academic_year', 'semester', 'term')

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - Semester {self.semester} ({self.get_term_display()})"

    @property
    def percentage(self):
        return (self.marks_obtained / self.total_marks) * 100 if self.total_marks else 0.0


class Assignment(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='assignments')
    academic_period = models.ForeignKey('AcademicPeriod', on_delete=models.SET_NULL, null=True, blank=True, related_name='assignments')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    due_date = models.DateField()
    file = models.FileField(upload_to='assignments/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.academic_period_id is None:
            self.academic_period = AcademicPeriod.current()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.course.code} - {self.title}"


class Exam(models.Model):
    EXAM_TYPES = (
        ('mid_term', 'Mid Term'),
        ('final_term', 'Final Term'),
    )
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='exams')
    academic_period = models.ForeignKey('AcademicPeriod', on_delete=models.SET_NULL, null=True, blank=True, related_name='exams')
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, related_name='created_exams')
    title = models.CharField(max_length=200)
    exam_type = models.CharField(max_length=20, choices=EXAM_TYPES)
    instructions = models.TextField(blank=True)
    file = models.FileField(upload_to='exams/', blank=True, null=True)
    due_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_open = models.BooleanField(default=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.academic_period_id is None:
            self.academic_period = AcademicPeriod.current()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.course.code} - {self.title} ({self.get_exam_type_display()})"


class TeacherNotification(models.Model):
    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name='notifications_sent')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='teacher_notifications')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='teacher_notifications')
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, null=True, blank=True, related_name='teacher_notifications')
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, null=True, blank=True, related_name='teacher_notifications')
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']


class Submission(models.Model):
    SUBMISSION_TYPES = (
        ('assignment', 'Assignment'),
        ('answer_sheet', 'Answer Sheet'),
    )

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='submissions')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='submissions')
    academic_period = models.ForeignKey('AcademicPeriod', on_delete=models.SET_NULL, null=True, blank=True, related_name='submissions')
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='submissions', null=True, blank=True)
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='submissions', null=True, blank=True)
    submission_type = models.CharField(max_length=20, choices=SUBMISSION_TYPES)
    exam_type = models.CharField(
        max_length=20,
        choices=(
            ('mid_term', 'Mid Term'),
            ('final_term', 'Final Term'),
            ('semester', 'Semester'),
        ),
        blank=True,
        null=True,
    )
    title = models.CharField(max_length=150)
    uploaded_file = models.FileField(upload_to='submissions/')
    submitted_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-submitted_on']

    def save(self, *args, **kwargs):
        if self.academic_period_id is None:
            self.academic_period = AcademicPeriod.current()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - {self.submission_type}"


class AssignmentMark(models.Model):
    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name='assignment_mark')
    marks = models.FloatField(default=0)
    is_correct = models.BooleanField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    checked_by = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='assignment_marks_checked')
    checked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-checked_at']

    def __str__(self):
        return f"{self.submission.student.student_id} - {self.marks}"


class PaperDrawing(models.Model):
    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name='paper_drawing')
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, related_name='paper_drawings')
    strokes = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ExamResult(models.Model):
    TERM_CHOICES = Student.TERM_CHOICES
    EXAM_TYPES = (
        ('mid_term', 'Mid Term'),
        ('final_term', 'Final Term'),
        ('semester', 'Semester'),
    )

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='exam_results')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='exam_results')
    academic_year = models.PositiveIntegerField(default=current_academic_year)
    semester = models.PositiveIntegerField(default=1)
    term = models.CharField(max_length=10, choices=TERM_CHOICES, default='fall')
    exam_type = models.CharField(max_length=20, choices=EXAM_TYPES)
    marks_obtained = models.FloatField()
    total_marks = models.FloatField(default=100.0)
    grade_letter = models.CharField(max_length=5, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    entered_on = models.DateField(auto_now_add=True)
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='exam_results_entered')

    class Meta:
        ordering = ['-entered_on']
        unique_together = ('student', 'course', 'academic_year', 'semester', 'term', 'exam_type')

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - Semester {self.semester} ({self.get_term_display()}) - {self.get_exam_type_display()}"

    @property
    def percentage(self):
        return (self.marks_obtained / self.total_marks) * 100 if self.total_marks else 0.0

    @property
    def assignment_component(self):
        grades = AssignmentGrade.objects.filter(student=self.student, course=self.course)
        average = sum(grade.percentage for grade in grades) / grades.count() if grades.exists() else 0
        return round(average * 0.10, 2)

    @property
    def attendance_component(self):
        records = AttendanceRecord.objects.filter(student=self.student, course=self.course)
        percentage = records.filter(present=True).count() / records.count() * 100 if records.exists() else 0
        return round(percentage * 0.10, 2)

    @property
    def answer_paper_component(self):
        exam_weight = 0.40 if self.exam_type in {'mid_term', 'final_term'} else 0.0
        return round(self.percentage * exam_weight, 2)

    @property
    def marks_grade(self):
        """Grade for this exam's marks using the published marks scale."""
        percentage = self.percentage
        if percentage >= 80:
            return 'A+'
        if percentage >= 70:
            return 'A'
        if percentage >= 60:
            return 'B'
        if percentage >= 50:
            return 'C'
        if percentage >= 40:
            return 'D'
        return 'F'

    @property
    def weighted_percentage(self):
        return round(self.assignment_component + self.attendance_component + self.answer_paper_component, 2)

    @property
    def calculated_grade(self):
        score = self.weighted_percentage
        if score >= 80:
            return 'A+'
        if score >= 70:
            return 'A'
        if score >= 60:
            return 'B'
        if score >= 50:
            return 'C'
        if score >= 40:
            return 'D'
        return 'F'

    def refresh_grade(self):
        calculated_grade = self.calculated_grade
        if self.grade_letter != calculated_grade:
            self.grade_letter = calculated_grade
            self.save(update_fields=['grade_letter'])


class CourseAudit(models.Model):
    ACTIONS = (
        ('created', 'Created'),
        ('updated', 'Updated'),
        ('deleted', 'Deleted'),
    )

    course_code = models.CharField(max_length=50)
    course_title = models.CharField(max_length=150, blank=True)
    department = models.CharField(max_length=50, blank=True)
    section = models.CharField(max_length=20, blank=True)
    action = models.CharField(max_length=10, choices=ACTIONS)
    performed_by = models.CharField(max_length=150, blank=True)
    details = models.TextField(blank=True)
    performed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-performed_at']

    def __str__(self):
        return f"{self.get_action_display()} {self.course_code} by {self.performed_by or 'system'} at {self.performed_at}"


class FaceMatchLog(models.Model):
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='face_match_logs')
    session = models.ForeignKey('AttendanceSession', on_delete=models.SET_NULL, null=True, blank=True, related_name='face_match_logs')
    attempted_at = models.DateTimeField(auto_now_add=True)
    distance = models.FloatField(null=True, blank=True)
    matched = models.BooleanField(default=False)
    backend = models.CharField(max_length=50, blank=True)
    candidate_image = models.FileField(upload_to='face_match_attempts/', null=True, blank=True)
    details = models.TextField(blank=True)

    class Meta:
        ordering = ['-attempted_at']

    def __str__(self):
        sid = self.student.student_id if self.student else 'unknown'
        return f"FaceMatchLog {sid} at {self.attempted_at} - matched={self.matched} dist={self.distance}"


class Payment(models.Model):
    STATUS_CHOICES = (
        ('initiated', 'Initiated'),
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    )

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    customer_phone = models.CharField(max_length=20, blank=True)
    currency = models.CharField(max_length=3, default='BDT')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='initiated')
    transaction_id = models.CharField(max_length=80, unique=True)
    gateway_transaction_id = models.CharField(max_length=80, blank=True)
    gateway_validation_id = models.CharField(max_length=120, blank=True)
    payment_method = models.CharField(max_length=40, blank=True)
    gateway_response = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.student.student_id} - {self.amount} {self.currency} - {self.status}'
