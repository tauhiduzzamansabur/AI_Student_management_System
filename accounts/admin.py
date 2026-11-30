from django.contrib import admin
from .models import AcademicEnrollment, AcademicPeriod, Exam, Institution, Teacher, Course, Student, AttendanceRecord, AssignmentGrade, OnlineClass, TeacherNotification, Payment

admin.site.register(Institution)
admin.site.register(Teacher)
admin.site.register(Course)
admin.site.register(Student)
admin.site.register(AttendanceRecord)
admin.site.register(AssignmentGrade)
admin.site.register(Exam)
admin.site.register(TeacherNotification)
admin.site.register(AcademicEnrollment)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
	list_display = ('transaction_id', 'student', 'amount', 'customer_phone', 'payment_method', 'status', 'created_at')
	list_filter = ('status', 'payment_method', 'currency')
	search_fields = ('transaction_id', 'gateway_transaction_id', 'student__student_id', 'student__full_name', 'student__email')
	readonly_fields = ('transaction_id', 'gateway_transaction_id', 'gateway_validation_id', 'gateway_response', 'created_at', 'updated_at')


@admin.register(AcademicPeriod)
class AcademicPeriodAdmin(admin.ModelAdmin):
	list_display = ('academic_year', 'semester', 'term', 'start_date', 'end_date', 'is_active')
	list_filter = ('academic_year', 'term', 'is_active')
	actions = None


@admin.register(OnlineClass)
class OnlineClassAdmin(admin.ModelAdmin):
	list_display = ('title', 'course', 'teacher', 'scheduled_start', 'scheduled_end', 'is_live', 'recording')
	list_filter = ('is_live', 'scheduled_start', 'scheduled_end')
	search_fields = ('title', 'course__code', 'course__title', 'teacher__full_name')
	readonly_fields = ('meeting_id', 'created_at')