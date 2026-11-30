from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0011_add_face_side_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='attendancerecord',
            name='attendance_method',
            field=models.CharField(default='manual', max_length=30),
        ),
        migrations.CreateModel(
            name='AttendanceSession',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('session_id', models.CharField(max_length=100, unique=True)),
                ('start_time', models.DateTimeField(auto_now_add=True)),
                ('end_time', models.DateTimeField(blank=True, null=True)),
                ('is_active', models.BooleanField(default=True)),
                ('allowed_until_minutes', models.PositiveIntegerField(default=15)),
                ('course', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='attendance_sessions', to='accounts.course')),
                ('teacher', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='attendance_sessions', to='accounts.teacher')),
            ],
        ),
        migrations.CreateModel(
            name='FaceMatchLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('attempted_at', models.DateTimeField(auto_now_add=True)),
                ('distance', models.FloatField(blank=True, null=True)),
                ('matched', models.BooleanField(default=False)),
                ('backend', models.CharField(blank=True, max_length=50)),
                ('candidate_image', models.FileField(blank=True, null=True, upload_to='face_match_attempts/')),
                ('details', models.TextField(blank=True)),
                ('session', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='face_match_logs', to='accounts.attendancesession')),
                ('student', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='face_match_logs', to='accounts.student')),
            ],
            options={
                'ordering': ['-attempted_at'],
            },
        ),
    ]