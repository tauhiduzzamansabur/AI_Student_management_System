from django.db import models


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

    def __str__(self):
        return f"{self.code} - {self.title}"


class Student(models.Model):
    student_id = models.CharField(max_length=20, unique=True)
    full_name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=15)
    date_of_birth = models.DateField()
    department = models.CharField(max_length=50)
    semester = models.PositiveIntegerField()
    admission_date = models.DateField()
    institution = models.ForeignKey(
        Institution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='students'
    )
    courses = models.ManyToManyField(Course, blank=True, related_name='students')

    def __str__(self):
        return f"{self.student_id} - {self.full_name}"


class AttendanceRecord(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='attendance_records')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='attendance_records')
    date = models.DateField()
    present = models.BooleanField(default=True)
    remarks = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = ('student', 'course', 'date')
        ordering = ['-date']

    def __str__(self):
        status = 'Present' if self.present else 'Absent'
        return f"{self.student.student_id} - {self.course.code} - {self.date} {status}"


class AssignmentGrade(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='grades')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='grades')
    assignment_name = models.CharField(max_length=150)
    score = models.FloatField()
    max_score = models.FloatField(default=100.0)
    date = models.DateField()
    due_date = models.DateField(blank=True, null=True)
    attachment = models.FileField(upload_to='assignments/', blank=True, null=True)
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='graded_assignments')

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - {self.assignment_name} ({self.score}/{self.max_score})"

    @property
    def percentage(self):
        return (self.score / self.max_score) * 100 if self.max_score else 0.0


class CourseResult(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='course_results')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='course_results')
    semester = models.PositiveIntegerField()
    marks_obtained = models.FloatField()
    total_marks = models.FloatField(default=100.0)
    grade_letter = models.CharField(max_length=5, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    entered_on = models.DateField(auto_now_add=True)
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='entered_results')

    class Meta:
        ordering = ['-entered_on']
        unique_together = ('student', 'course', 'semester')

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - Semester {self.semester}"

    @property
    def percentage(self):
        return (self.marks_obtained / self.total_marks) * 100 if self.total_marks else 0.0


class Assignment(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='assignments')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    due_date = models.DateField()
    file = models.FileField(upload_to='assignments/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.course.code} - {self.title}"


class Submission(models.Model):
    SUBMISSION_TYPES = (
        ('assignment', 'Assignment'),
        ('answer_sheet', 'Answer Sheet'),
    )

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='submissions')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='submissions')
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='submissions', null=True, blank=True)
    submission_type = models.CharField(max_length=20, choices=SUBMISSION_TYPES)
    title = models.CharField(max_length=150)
    uploaded_file = models.FileField(upload_to='submissions/')
    submitted_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-submitted_on']

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - {self.submission_type}"


class AssignmentMark(models.Model):
    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name='assignment_mark')
    marks = models.FloatField(default=0)
    feedback = models.TextField(blank=True)
    checked_by = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='assignment_marks_checked')
    checked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-checked_at']

    def __str__(self):
        return f"{self.submission.student.student_id} - {self.marks}"


class ExamResult(models.Model):
    EXAM_TYPES = (
        ('mid_term', 'Mid Term'),
        ('final_term', 'Final Term'),
        ('semester', 'Semester'),
    )

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='exam_results')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='exam_results')
    exam_type = models.CharField(max_length=20, choices=EXAM_TYPES)
    marks_obtained = models.FloatField()
    total_marks = models.FloatField(default=100.0)
    grade_letter = models.CharField(max_length=5, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    entered_on = models.DateField(auto_now_add=True)
    teacher = models.ForeignKey(Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name='exam_results_entered')

    class Meta:
        ordering = ['-entered_on']
        unique_together = ('student', 'course', 'exam_type')

    def __str__(self):
        return f"{self.student.student_id} - {self.course.code} - {self.get_exam_type_display()}"

    @property
    def percentage(self):
        return (self.marks_obtained / self.total_marks) * 100 if self.total_marks else 0.0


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
