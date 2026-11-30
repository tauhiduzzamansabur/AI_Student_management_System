from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0009_assignment_assignmentmark_submission_assignment'),
    ]

    operations = [
        migrations.AddField(
            model_name='student',
            name='face_image',
            field=models.FileField(upload_to='student_faces/', null=True, blank=True),
        ),
        migrations.AddField(
            model_name='student',
            name='face_encoding',
            field=models.JSONField(null=True, blank=True),
        ),
    ]
