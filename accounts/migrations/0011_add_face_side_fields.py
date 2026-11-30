from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0010_add_face_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='student',
            name='face_image_left',
            field=models.FileField(upload_to='student_faces/', null=True, blank=True),
        ),
        migrations.AddField(
            model_name='student',
            name='face_encoding_left',
            field=models.JSONField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name='student',
            name='face_image_right',
            field=models.FileField(upload_to='student_faces/', null=True, blank=True),
        ),
        migrations.AddField(
            model_name='student',
            name='face_encoding_right',
            field=models.JSONField(null=True, blank=True),
        ),
    ]
