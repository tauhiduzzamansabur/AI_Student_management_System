from django.contrib import admin
from .models import Institution, Teacher, Course, Student, AttendanceRecord, AssignmentGrade

admin.site.register(Institution)
admin.site.register(Teacher)
admin.site.register(Course)
admin.site.register(Student)
admin.site.register(AttendanceRecord)
admin.site.register(AssignmentGrade)