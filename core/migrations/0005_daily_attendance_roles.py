from zoneinfo import ZoneInfo

from django.db import migrations, models


def backfill_days(apps, schema_editor):
    Record = apps.get_model('core', 'AttendanceRecord')
    Audit = apps.get_model('core', 'AttendanceAuditLog')
    groups = {}
    zone = ZoneInfo('Asia/Tashkent')
    for record in Record.objects.all().order_by('clock_in', 'pk'):
        local_day = record.clock_in.astimezone(zone).date()
        groups.setdefault((record.employee_id, local_day), []).append(record)
    for (_, day), records in groups.items():
        keeper = records[0]
        if len(records) > 1:
            keeper.merged_segments = [
                {'id': str(item.pk), 'branch_id': str(item.branch_id),
                 'clock_in': item.clock_in.isoformat(),
                 'clock_out': item.clock_out.isoformat() if item.clock_out else None}
                for item in records
            ]
            keeper.clock_in = min(item.clock_in for item in records)
            keeper.clock_out = None if any(item.clock_out is None for item in records) else max(item.clock_out for item in records)
            for duplicate in records[1:]:
                Audit.objects.filter(attendance=duplicate).update(attendance=keeper)
                duplicate.delete()
        keeper.work_date = day
        keeper.save(update_fields=['clock_in', 'clock_out', 'work_date', 'merged_segments'])


class Migration(migrations.Migration):
    dependencies = [('core', '0004_branches')]
    operations = [
        migrations.AddField(model_name='attendancerecord', name='work_date', field=models.DateField(editable=False, null=True)),
        migrations.AddField(model_name='attendancerecord', name='merged_segments', field=models.JSONField(default=list, editable=False)),
        migrations.RunPython(backfill_days, migrations.RunPython.noop),
        migrations.AlterField(model_name='attendancerecord', name='work_date', field=models.DateField(editable=False)),
        migrations.AddConstraint(model_name='attendancerecord', constraint=models.UniqueConstraint(fields=('employee', 'work_date'), name='one_attendance_per_employee_day')),
        migrations.AlterModelOptions(name='branch', options={'ordering': ['name'], 'permissions': [
            ('workspace_dashboard', 'View workspace dashboard'),
            ('workspace_time_view', 'View time control'),
            ('workspace_time_manage', 'Start, stop, and add work time'),
            ('workspace_employees_view', 'View employees and schedules'),
            ('workspace_employees_manage', 'Manage employees and schedules'),
            ('workspace_attendance_view', 'View attendance'),
            ('workspace_attendance_correct', 'Correct attendance'),
            ('workspace_export', 'Export attendance CSV'),
            ('workspace_branches', 'Manage branches'),
            ('workspace_device', 'View device access page'),
        ]}),
    ]
