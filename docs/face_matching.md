Face matching and attendance — usage & privacy

Overview

This project supports registering students with a reference face image (or three-pose captures) and verifying attendance by comparing a freshly-captured image to the stored reference embedding.

How it works

- Enrollment
  - Students can enroll during `student_profile_setup` or via account registration by providing either three captured poses (front/left/right) or a single uploaded image.
  - The server computes a face embedding for the provided image(s) and stores it in the `Student` model (`face_encoding`, `face_encoding_left`, `face_encoding_right`).

- Attendance verification
  - A teacher starts an `AttendanceSession` and students submit a captured image with a `liveness` flag.
  - The server computes the embedding for the captured image and compares it against the enrolled embedding(s) using a configurable tolerance.
  - If matched, an `AttendanceRecord` is created/updated for the student.
  - All attempts are logged in `FaceMatchLog` for admin review.

Configuration

- `FACE_MATCH_TOLERANCE` (default `0.6`) in `config/settings.py`. Lower values are stricter; typical values: `0.4` (strict) — `0.6` (lenient) depending on model and data quality.

Admin review

- Admins can review verification attempts at: `/manage/face-match-logs/`.
- From the review page, admins can toggle the matched flag or mark a student present/absent (which creates/updates an `AttendanceRecord`).

Privacy & legal guidance

- Obtain explicit consent from students (or guardians where required) before enrolling biometric data.
- Store embeddings instead of raw images where possible; embeddings are still biometric data and must be treated as sensitive.
- Limit retention: purge logs and images older than your policy requires.
- Secure storage: enable disk encryption and restrict access to staff who need it.
- Provide an opt-out path and manual attendance alternatives.

Recommendations

- During pilot runs, use a stricter tolerance (0.4–0.5) to reduce false positives, and review mismatches via the admin UI.
- Capture enrollment photos in controlled lighting and neutral pose for better embeddings.

Files added/modified

- `accounts/views.py` — enrollment & verification flows, logging and admin actions
- `accounts/models.py` — `FaceMatchLog` model
- `templates/face_match_logs.html` — admin UI
- `config/settings.py` — `FACE_MATCH_TOLERANCE` setting

