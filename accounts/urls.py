from django.urls import path, reverse_lazy
from django.contrib.auth import views as auth_views
from . import views

# URL names are the contract between browser links/forms and view functions.
# Changing a name requires updating every matching {% url %} or reverse() call.
urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('password-reset/', auth_views.PasswordResetView.as_view(
        form_class=views.ProfileEmailPasswordResetForm,
        template_name='password_reset.html',
        email_template_name='password_reset_email.html',
        subject_template_name='registration/password_reset_subject.txt',
        success_url=reverse_lazy('password_reset_done')
    ), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name='password_reset_done.html'
    ), name='password_reset_done'),
    path('password-reset-confirm/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='password_reset_confirm.html',
        success_url=reverse_lazy('password_reset_complete')
    ), name='password_reset_confirm'),
    path('password-reset-complete/', auth_views.PasswordResetCompleteView.as_view(
        template_name='password_reset_complete.html'
    ), name='password_reset_complete'),
    path('register/', views.register, name='register'),
    path('logout/', views.logout_view, name='logout'),
    path('unauthorized/', views.unauthorized, name='unauthorized'),
    path('student/profile-setup/', views.student_profile_setup, name='student_profile_setup'),
    path('teacher/profile-setup/', views.teacher_profile_setup, name='teacher_profile_setup'),
    path('teacher/notifications/send/', views.send_teacher_notification, name='send_teacher_notification'),
    path('teacher/attendance/', views.teacher_attendance, name='teacher_attendance'),
    path('online-classes/', views.online_classes, name='online_classes'),
    path('online-classes/<int:class_id>/room/', views.online_class_room, name='online_class_room'),
    path('online-classes/<int:class_id>/recording/', views.online_class_recording, name='online_class_recording'),
    path('teacher/results/', views.teacher_results, name='teacher_results'),
    path('teacher/assignments/', views.teacher_assignments, name='teacher_assignments'),
    path('teacher/exams/', views.teacher_exams, name='teacher_exams'),
    path('teacher/course/<int:course_id>/', views.teacher_course_detail, name='teacher_course_detail'),
    path('teacher/student/<int:student_id>/', views.teacher_student_profile, name='teacher_student_profile'),
    path('student/report/', views.student_academic_report, name='student_academic_report'),
    path('student/submissions/', views.student_submissions, name='student_submissions'),
    path('submissions/<int:submission_id>/review/', views.submission_review, name='submission_review'),
    path('course/<int:course_id>/', views.course_detail, name='course_detail'),

    path('student/add/', views.add_student, name='add_student'),
    path('courses/manage/', views.manage_courses, name='manage_courses'),
    path('students/enroll/', views.enroll_student, name='enroll_student'),
    path('students/enrolled-list/', views.enrolled_student_list, name='enrolled_student_list'),
    path('manage-user-accounts/', views.admin_user_password_reset, name='admin_user_password_reset'),
    path('students/enroll/<int:student_id>/', views.enroll_student, name='enroll_student_for_student'),
    path('courses/<int:course_id>/edit/', views.edit_course, name='edit_course'),
    path('courses/<int:course_id>/delete/', views.delete_course, name='delete_course'),
    path('api/courses/', views.course_list_api, name='api_courses'),
    path('manage/course-permissions/', views.manage_course_permissions, name='manage_course_permissions'),
    path('manage/course-permissions/group/<int:group_id>/perms/', views.group_course_permissions, name='group_course_perms'),
    path('manage/courses/export-csv/', views.export_courses_csv, name='export_courses_csv'),
    path('manage/courses/import-csv/', views.import_courses_csv, name='import_courses_csv'),
    path('manage/courses/import-csv/preview/', views.import_courses_preview, name='import_courses_preview'),
    path('manage/courses/import-csv/status/<str:job_id>/', views.import_status, name='import_status'),
    path('manage/courses/import-csv/status/<str:job_id>/api/', views.import_status_api, name='import_status_api'),

    path(
        'student/<int:id>/edit/',
        views.edit_student,
        name='edit_student'
    ),

    path(
        'student/<int:id>/delete/',
        views.delete_student,
        name='delete_student'
    ),

    path(
    "student/verify/",
    views.student_verify,
    name="student_verify"
    ),

    path(
    "student/portal/",
    views.student_portal,
    name="student_portal"
    ),
    path('student/payment/', views.student_payment, name='student_payment'),
    path('student/payment/verify/', views.student_payment_verify, name='student_payment_verify'),
    path('student/payment/processing/', views.student_payment_processing, name='student_payment_processing'),
    path('payments/success/', views.payment_success, name='payment_success'),
    path('payments/fail/', views.payment_fail, name='payment_fail'),
    path('payments/cancel/', views.payment_cancel, name='payment_cancel'),
    path('payments/ipn/', views.payment_ipn, name='payment_ipn'),
    path('student/face-enroll/', views.student_face_enroll, name='student_face_enroll'),
    path('manage/students/<int:student_id>/face-enroll/', views.admin_face_enroll, name='admin_face_enroll'),
    path('student/attendance/verify/', views.verify_attendance, name='verify_attendance'),
    path('teacher/attendance/live/<str:session_id>/', views.teacher_attendance_live, name='teacher_attendance_live'),
    path('api/active_attendance_sessions/', views.active_attendance_sessions_api, name='api_active_attendance_sessions'),
    path('student/attendance/start/', views.start_scheduled_attendance, name='start_scheduled_attendance'),
    path('api/chatbot/', views.project_chatbot, name='project_chatbot'),
    path('teacher/attendance/end/<str:session_id>/', views.end_attendance_session, name='end_attendance_session'),
    path('attendance/session/<str:session_id>/status/', views.attendance_session_status, name='attendance_session_status'),
    path('manage/face-match-logs/', views.face_match_logs, name='face_match_logs'),
    path('manage/face-match-logs/<int:log_id>/resolve/', views.resolve_face_match_log, name='resolve_face_match_log'),
    path('debug/face-diagnose/', views.face_diagnostic, name='face_diagnostic'),
    path('reports/', views.reports, name='reports')
]
