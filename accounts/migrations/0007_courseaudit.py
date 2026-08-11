from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0006_examresult'),
    ]

    operations = [
        migrations.CreateModel(
            name='CourseAudit',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('course_code', models.CharField(max_length=50)),
                ('course_title', models.CharField(blank=True, max_length=150)),
                ('department', models.CharField(blank=True, max_length=50)),
                ('section', models.CharField(blank=True, max_length=20)),
                ('action', models.CharField(choices=[('created', 'Created'), ('updated', 'Updated'), ('deleted', 'Deleted')], max_length=10)),
                ('details', models.TextField(blank=True)),
                ('performed_at', models.DateTimeField(auto_now_add=True)),
                ('performed_by', models.CharField(blank=True, max_length=150)),
            ],
            options={
                'ordering': ['-performed_at'],
            },
        ),
    ]
