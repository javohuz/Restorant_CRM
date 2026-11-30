import uuid

from django.db import migrations, models
import django.db.models.deletion


def backfill_main_branch(apps, schema_editor):
    Branch = apps.get_model('core', 'Branch')
    Employee = apps.get_model('core', 'Employee')
    AttendanceRecord = apps.get_model('core', 'AttendanceRecord')
    ShiftSchedule = apps.get_model('core', 'ShiftSchedule')
    main, _ = Branch.objects.get_or_create(
        code='main', defaults={'name': 'Main Restaurant'},
    )
    Employee.objects.filter(branch__isnull=True).update(branch=main)
    AttendanceRecord.objects.filter(branch__isnull=True).update(branch=main)
    ShiftSchedule.objects.filter(branch__isnull=True).update(branch=main)


class Migration(migrations.Migration):
    dependencies = [('core', '0003_remove_employee_pin_hash_attendanceauditlog_reason_and_more')]

    operations = [
        migrations.CreateModel(
            name='Branch',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=120, unique=True)),
                ('code', models.SlugField(max_length=40, unique=True)),
                ('address', models.CharField(blank=True, max_length=240)),
                ('default_start_time', models.TimeField(default='09:00')),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={'ordering': ['name']},
        ),
        migrations.AddField(
            model_name='employee', name='branch',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='employees', to='core.branch'),
        ),
        migrations.AddField(
            model_name='attendancerecord', name='branch',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='attendance_records', to='core.branch'),
        ),
        migrations.AddField(
            model_name='shiftschedule', name='branch',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='shifts', to='core.branch'),
        ),
        migrations.RunPython(backfill_main_branch, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='employee', name='branch',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='employees', to='core.branch'),
        ),
        migrations.AlterField(
            model_name='attendancerecord', name='branch',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='attendance_records', to='core.branch'),
        ),
        migrations.AlterField(
            model_name='shiftschedule', name='branch',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='shifts', to='core.branch'),
        ),
    ]
