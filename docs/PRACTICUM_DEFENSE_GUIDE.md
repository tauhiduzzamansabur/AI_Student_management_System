# AI Student Management System: Practicum Defense Guide

এই নথিটি defense-এর সময় project explain করার জন্য তৈরি। Project-এর মূল flow হলো:

`Browser -> URL -> View -> Model/Service -> Database/Media -> Template/JSON response`

Teacher/student real-time feature-এ flow হয়:

`Browser JavaScript -> WebSocket/HTTP endpoint -> Consumer/View -> Database or media file`

## 1. Project-এর এক মিনিটের পরিচয়

এটি Django-ভিত্তিক AI Student Management System। এতে administrator student/course/user manage করতে পারে, teacher attendance, assignment, exam ও online class পরিচালনা করতে পারে, আর student নিজের course, attendance, result, submission ও class recording দেখতে পারে। Face recognition ব্যবহার করে live attendance নেওয়া হয় এবং chatbot academic information খুঁজে উত্তর দেয়।

## 2. Root folder map

| Folder/file | কী আছে | এখানে change করলে কী বদলায় |
|---|---|---|
| `manage.py` | Django command entry point | `runserver`, `test`, `migrate`, `check` command চালানোর ভিত্তি বদলাবে |
| `config/` | পুরো project configuration | database, installed apps, middleware, root URL, ASGI/WSGI behavior বদলাবে |
| `accounts/` | মূল application এবং business logic | authentication, views, models, attendance, grading, chatbot, online class বদলাবে |
| `templates/` | server-rendered HTML pages | browser-এর page layout, text, form, table, button বদলাবে |
| `static/css/` | shared CSS | পুরো webapp-এর color, spacing, typography, responsive appearance বদলাবে |
| `media/` | runtime uploaded files | assignment, exam, face image, submission ও recording জমা থাকে |
| `accounts/migrations/` | database schema history | model-এর database structure version-by-version বদলায়; manually edit করা উচিত নয় |
| `docs/` | project documentation | code behavior বদলায় না; explanation এবং operation guide রাখা হয় |
| `requirements.txt` | Python dependency list | নতুন package install/remove হলে runtime capability বদলাবে |
| `db.sqlite3` | local database | বর্তমান data থাকে; source code নয়, production-এ database আলাদা হওয়া উচিত |
| `assignments/`, `submissions/`, `student_faces/` | upload output/directories | user-uploaded files থাকে; এগুলো code module নয় |

## 3. Configuration flow

### `config/settings.py`

এখানে Django project-এর global configuration:

- `INSTALLED_APPS`: Django built-in apps এবং `accounts` app register করে।
- `MIDDLEWARE`: session, authentication, CSRF, messages এবং security middleware চালায়।
- `ROOT_URLCONF`: root route হিসেবে `config.urls` ব্যবহার করে।
- `TEMPLATES['DIRS']`: root `templates/` folder থেকে HTML খোঁজে।
- `DATABASES`: local development-এ SQLite ব্যবহার করে।
- `STATIC_URL`, `STATICFILES_DIRS`: CSS/JavaScript/static asset configure করে।
- `MEDIA_URL`, `MEDIA_ROOT`: uploaded file কোথায় save এবং serve হবে তা নির্ধারণ করে।
- `AI_*`: optional OpenAI-compatible provider configure করে; API key environment variable থেকে নিতে হয়।
- `REDIS_URL`, `CELERY_*`, `CACHES`: optional Redis/Celery background processing configure করে।
- `FACE_MATCH_TOLERANCE`: face matching কতটা strict হবে তা নিয়ন্ত্রণ করে। Lower value মানে stricter matching।

Defense point: `DEBUG=True` এবং source code secret key development-এর জন্য; production-এ environment variable, `DEBUG=False`, HTTPS এবং protected media দরকার।

### `config/urls.py`

- `/admin/` Django admin-এ যায়।
- অন্য সব route `accounts.urls`-এ পাঠানো হয়।
- `DEBUG=True` হলে media file সরাসরি Django serve করে। Production-এ private media এভাবে public করা উচিত নয়।

### `config/asgi.py`, `config/wsgi.py`

- `wsgi.py` traditional HTTP deployment-এর entry point।
- `asgi.py` HTTP-এর পাশাপাশি Channels থাকলে WebSocket route চালায়। Online class signaling এবং live attendance-এর জন্য ASGI দরকার।

### `config/celery.py`

Celery application তৈরি করে। Redis broker ব্যবহার করে বড় CSV import-এর মতো কাজ request থেকে আলাদা worker-এ চালানো যায়।

## 4. `accounts` app-এর file relationship

### `accounts/models.py`

Database-এর প্রধান entities:

- `Institution`: institution information।
- `Teacher`: teacher profile; Django user-এর email-এর সঙ্গে link করা হয়।
- `Student`: student profile, course membership, face image ও JSON face encoding রাখে।
- `Course`: code, title, department, section এবং assigned teacher রাখে।
- `AcademicPeriod`: semester/term-এর active period।
- `AcademicEnrollment`: period-specific student-course enrollment।
- `AttendanceRecord`: student, course, date, present/absent এবং method রাখে।
- `AttendanceSession`: live attendance session-এর state রাখে।
- `OnlineClass`: scheduled class, live status এবং `recording` file রাখে। Recording `media/class_recordings/`-এ যায়।
- `Assignment`, `AssignmentGrade`, `Submission`, `AssignmentMark`: assignment publish, upload, marking ও grade flow।
- `Exam`, `ExamResult`: mid-term/final exam এবং result flow।
- `PaperDrawing`: teacher-এর answer-sheet annotation।
- `TeacherNotification`: teacher থেকে student notification।
- `FaceMatchLog`: face verification attempt audit করে।
- `CourseAudit`: course change tracking।

Model-এর field change করলে database schema বদলায়। সঠিক flow: model edit -> `makemigrations` -> migration review -> `migrate` -> test।

### `accounts/urls.py`

এটি app-level route table। Route নিজে business logic করে না; route একটি URL name দিয়ে view function-এ request পাঠায়। Template-এ `{% url 'route_name' %}` ব্যবহার হলে এই name change করলে template/link-ও update করতে হবে।

গুরুত্বপূর্ণ route group:

- auth: `login`, `logout`, `register`, password reset
- teacher: attendance, assignments, exams, results, course details
- student: portal, report, submissions, verification, face enrollment
- online class: `online-classes`, room, recording
- admin/course: add student, manage courses, import/export, permissions
- API/real-time: chatbot, active attendance sessions, WebSocket routing

### `accounts/views.py`

এটি request/response orchestration layer। View সাধারণত:

1. user/session/permission check করে;
2. form বা POST data নেয়;
3. model query/create/update করে;
4. HTML template অথবা JSON/redirect response দেয়।

Defense-এর জন্য গুরুত্বপূর্ণ view area:

- `home`: role অনুযায়ী dashboard নির্বাচন করে।
- `login_view`: username, email, student ID বা name দিয়ে login support করে।
- `online_classes`: teacher class schedule করে; student enrolled course-এর class list দেখে।
- `online_class_room`: live class start/end এবং WebRTC page render করে।
- `online_class_recording`: assigned teacher upload করতে পারে; enrolled student শুধু existing recording দেখতে পারে।
- attendance views: manual/live/face-based attendance flow।
- assignment/exam/submission views: teacher publish/mark করে, student upload করে।
- `student_academic_report`: attendance, assignment, exam এবং published result combine করে report বানায়।
- `project_chatbot`: authenticated user-এর role অনুযায়ী chatbot answer দেয়।
- course import/export views: CSV upload, update/create, background progress handle করে।

## 5. Role এবং authorization

### Administrator

সাধারণত `is_superuser=True` user। Student, course, permission, face log এবং account management করতে পারে।

### Teacher

Django user-এর `is_staff=True` এবং matching `Teacher.email` profile থাকে। Teacher নিজের assigned course-এর attendance, assignment, exam, class এবং student information manage করে।

### Student

Django login user-এর সঙ্গে `Student` profile থাকে। `verified_student_id` session-এ verification-এর পর selected student profile রাখা হয়। Student নিজের enrolled course-এর data দেখে।

Defense explanation:

- Login identity এবং academic identity আলাদা model-এ রাখা হয়েছে।
- Email mismatch হলেও verified student session ব্যবহার করা হয়, কারণ student verification flow-তে session authoritative।
- Teacher নিজের assigned course-এর বাইরে action করতে পারে না।
- Recording upload teacher-only; student read-only।

## 6. Online class ও recording flow

1. Teacher `online_classes` page-এ course, title, start/end time দিয়ে class schedule করে।
2. `OnlineClass` row database-এ তৈরি হয়।
3. Teacher scheduled time-এর মধ্যে room-এ গিয়ে class start করে।
4. `online_class_room.html` browser camera/microphone নেয় এবং WebSocket/WebRTC signaling চালায়।
5. Teacher `MediaRecorder` দিয়ে browser-side video capture করে।
6. Stop করলে JavaScript `POST /online-classes/<id>/recording/` endpoint-এ WebM upload করে।
7. `online_class_recording` view file `OnlineClass.recording` field-এ save করে।
8. Teacher অথবা enrolled student recording link click করলে endpoint existing media file-এ redirect করে।

কোথায় change করলে কী হবে:

- Schedule form/template change: teacher-এর class creation UI বদলাবে।
- `OnlineClass` model field change: database migration লাগবে।
- `online_class_room.html` JavaScript change: camera, WebRTC, recording button বা upload behavior বদলাবে।
- `online_class_room` view change: class start/access timing বদলাবে।
- `online_class_recording` view change: upload/view authorization এবং file behavior বদলাবে।
- `MEDIA_ROOT`/upload_to change: recording storage location বদলাবে।
- `consumers.py`/`routing.py` change: WebSocket connection/signaling behavior বদলাবে।

## 7. Attendance এবং face recognition flow

### Manual attendance

Teacher course/date/student select করে `teacher_attendance` view-এ POST করে। View `AttendanceRecord` create/update করে। `teacher_attendance.html` form এবং `teacher_course_detail.html` result table দেখায়।

### Live attendance

Teacher session শুরু করে -> `AttendanceSession` তৈরি হয় -> student active session দেখে -> face capture upload করে -> `verify_attendance` face match করে -> matching হলে `AttendanceRecord` present হয়।

### Face files

- `face_utils.py`: image bytes থেকে encoding বের করা, backend/fallback এবং distance calculation।
- `Student.face_encoding`: JSON embedding store করে।
- `face_match_attempts/` বা `media/face_match_attempts/`: attempt image/audit output।
- `face_match_logs.html`: admin review করে।

কোথায় change করলে কী হবে:

- `FACE_MATCH_TOLERANCE`: matching strictness বদলাবে।
- `face_utils.py`: image processing/matching algorithm বদলাবে।
- `verify_attendance` view: identity check, liveness, course membership ও attendance save policy বদলাবে।
- `student_live_attendance.html`: camera capture এবং user message বদলাবে।
- `tests_face.py`: face workflow regression coverage।

## 8. Assignment, submission, grading এবং exam flow

1. Teacher `teacher_assignments.html` দিয়ে assignment বা marks তৈরি করে।
2. Student `student_submissions.html` থেকে enrolled course-এর জন্য file upload করে।
3. `Submission` file metadata database-এ এবং actual file `media/submissions/`-এ থাকে।
4. Teacher `submission_review.html` বা teacher review page-এ submission দেখে mark/feedback/drawing save করে।
5. `grading.py` attendance, assignment, mid-term এবং final-term-এর weighted calculation করে।
6. Student `student_academic_report.html`-এ academic result দেখে।

বর্তমান weighted grading concept:

- Attendance: 10%
- Assignment: 10%
- Mid-term: 40%
- Final-term: 40%

কোথায় change করলে কী হবে:

- `teacher_assignments.html`: teacher form/table UI বদলাবে।
- assignment/submission views: upload ও marking rules বদলাবে।
- `grading.py`: final percentage/grade calculation বদলাবে।
- `student_academic_report` view/template: report data বা presentation বদলাবে।
- `Assignment`, `Submission`, `AssignmentMark`, `ExamResult` model: database relation/field বদলাবে।

## 9. Chatbot এবং AI

- `chatbot.py`: role-aware deterministic academic query handling; teacher/student permission অনুযায়ী course data filter করে।
- `rag.py`: local retrieval context এবং academic recommendations।
- `ai.py`: optional external OpenAI-compatible provider call।
- `views.py::project_chatbot`: authenticated request নেয় এবং 500-character limit enforce করে।
- `templates/base.html`: chatbot widget UI embedded থাকে।

কোথায় change করলে কী হবে:

- `base.html`: chatbot button, panel, client-side request UI বদলাবে।
- `chatbot.py`: supported question/answer এবং permission behavior বদলাবে।
- `rag.py`: context/document selection বদলাবে।
- `ai.py` বা settings environment variable: external AI provider/model বদলাবে।

Defense warning: student grades, attendance, contact বা face-related data external AI provider-এ পাঠানোর আগে privacy policy, consent এবং data minimization explain করতে হবে।

## 10. Celery, Redis এবং real-time files

- `accounts/tasks.py`: background course CSV import task।
- `accounts/consumers.py`: WebSocket consumer; online class signaling/live attendance messages handle করে।
- `accounts/routing.py`: WebSocket URL pattern।
- `config/asgi.py`: WebSocket application wire করে।
- `config/celery.py`: Celery app এবং Redis broker setup।

Celery/Redis না থাকলে code fallback/local cache ব্যবহার করতে পারে, কিন্তু production background processing-এর জন্য worker ও broker দরকার।

## 11. Templates এবং frontend relationship

সব page সাধারণত `templates/base.html` extend করে। তাই base template-এ change করলে navbar, global CSS/JS, chatbot এবং common message সব page-এ প্রভাব পড়ে।

প্রধান page groups:

- Admin: `home.html`, `add_student.html`, `manage_courses.html`, `manage_permissions.html`
- Teacher: `teacher_home.html`, `teacher_attendance.html`, `teacher_assignments.html`, `teacher_exams.html`, `teacher_results.html`
- Student: `student_portal.html`, `student_academic_report.html`, `student_submissions.html`, `student_live_attendance.html`
- Online class: `online_classes.html`, `online_class_room.html`
- Auth: `login.html`, `register.html`, password reset templates
- Review: `submission_review.html`, `teacher_submission_review.html`, `teacher_student_profile.html`

Template-এ `{% url %}` route name, `{% csrf_token %}`, context variable এবং JavaScript endpoint-এর মধ্যে mismatch হলে page load বা form submit ভাঙতে পারে।

## 12. Static এবং media

- `static/css/style.css`: shared visual design। এখানে CSS selector/color/spacing change করলে বহু page একসঙ্গে বদলায়।
- `static/vendor/`: third-party frontend asset।
- `media/`: runtime upload; source code হিসেবে commit করা উচিত নয়।
- `student_faces/`, `assignments/`, `submissions/`: local upload output-এর directory; sensitive file access control দরকার।

## 13. Tests

বর্তমান test files:

- `accounts/tests.py`: online class, student, teacher, course, permissions, chatbot, assignment, grading, report workflow।
- `accounts/tests_face.py`: face enrollment, session-based verification, match/mismatch attendance।

Run commands:

```powershell
python manage.py check
python manage.py test accounts
python manage.py makemigrations --check
```

Current verified result: full `accounts` suite-এ 49 tests pass করেছে।

## 14. Defense-এ change impact বোঝানোর formula

যে কোনো change explain করার সময় বলবে:

1. কোন user action বা requirement change হচ্ছে?
2. কোন URL এই request নেয়?
3. কোন view validation/business logic চালায়?
4. কোন model/database/media data বদলায়?
5. কোন template/JavaScript response দেখায়?
6. কোন test এই behavior protect করে?

উদাহরণ: “Student recording দেখতে পারছে না”:

`online_classes.html` link -> `accounts.urls` route -> `online_class_recording` authorization -> `OnlineClass.recording` -> media redirect। Login email ও verified session identity mismatch হলে view-তে fallback যোগ করতে হয়; তারপর `accounts/tests.py`-এ regression test লিখতে হয়।

## 15. গুরুত্বপূর্ণ নিরাপত্তা ও limitation

Defense-এ নিজে থেকে স্বীকার করা ভালো:

- Production-এ `DEBUG=False`, secret environment variable, HTTPS দরকার।
- Uploaded media private data; direct public media serving production-এ যথেষ্ট নিরাপদ নয়।
- WebSocket consumer-এ authentication/authorization audit করা দরকার।
- Face encoding, face image, grades, attendance ও contact information sensitive data।
- Upload validation সব endpoint-এ consistent করা দরকার।
- `channels` optional হলেও real-time feature চালাতে package এবং ASGI server দরকার।

## 16. Useful defense commands

```powershell
python manage.py runserver
python manage.py shell
python manage.py showmigrations
python manage.py makemigrations
python manage.py migrate
python manage.py test accounts
```

Development server সাধারণত `http://127.0.0.1:8000/`-এ চলে।
