from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0012_attendancerecord_attendance_method_attendancesession_and_facematchlog'),
    ]

    operations = [
        migrations.AddField(
            model_name='course',
            name='attendance_end_time',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='course',
            name='attendance_start_time',
            field=models.TimeField(blank=True, null=True),
        ),
    ]