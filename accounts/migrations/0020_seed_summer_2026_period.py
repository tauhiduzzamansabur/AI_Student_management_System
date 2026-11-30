from django.db import migrations


def create_current_period(apps, schema_editor):
    AcademicPeriod = apps.get_model('accounts', 'AcademicPeriod')
    if not AcademicPeriod.objects.filter(is_active=True).exists():
        AcademicPeriod.objects.create(
            academic_year=2026,
            semester=1,
            term='summer',
            is_active=True,
        )


def keep_existing_periods(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0019_academicperiod_alter_courseresult_unique_together_and_more'),
    ]

    operations = [
        migrations.RunPython(create_current_period, keep_existing_periods),
    ]
