from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('core', '0005_daily_attendance_roles')]

    operations = [
        migrations.RenameField(
            model_name='attendanceauditlog',
            old_name='reason',
            new_name='info',
        ),
    ]
