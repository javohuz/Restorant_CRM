from django.db import migrations


def assign_existing_employee_branch(apps, schema_editor):
    User = apps.get_model('core', 'User')
    Employee = apps.get_model('core', 'Employee')
    for employee in Employee.objects.exclude(account_id__isnull=True).iterator():
        user = User.objects.get(pk=employee.account_id)
        if user.is_superuser:
            continue
        if user.is_staff or user.groups.exists() or user.user_permissions.exists():
            user.allowed_branches.add(employee.branch_id)


class Migration(migrations.Migration):
    dependencies = [('core', '0011_branch_allowed_radius_m_branch_latitude_and_more')]

    operations = [migrations.RunPython(assign_existing_employee_branch, migrations.RunPython.noop)]
