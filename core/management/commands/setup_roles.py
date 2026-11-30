from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand


ROLES = {
    'Workspace Manager': (
        'workspace_dashboard', 'workspace_time_view', 'workspace_time_manage',
        'workspace_employees_view', 'workspace_employees_manage',
        'workspace_attendance_view', 'workspace_attendance_correct',
        'workspace_export', 'workspace_branches',
    ),
    'Time Supervisor': (
        'workspace_dashboard', 'workspace_time_view', 'workspace_time_manage',
        'workspace_employees_view', 'workspace_attendance_view',
        'workspace_attendance_correct', 'workspace_export',
    ),
    'Attendance Viewer': (
        'workspace_dashboard', 'workspace_time_view',
        'workspace_employees_view', 'workspace_attendance_view', 'workspace_export',
    ),
}


class Command(BaseCommand):
    help = 'Create example page-access groups. Existing group memberships are not changed.'

    def handle(self, *args, **options):
        for name, codes in ROLES.items():
            group, created = Group.objects.get_or_create(name=name)
            permissions = Permission.objects.filter(content_type__app_label='core', content_type__model='branch', codename__in=codes)
            if created:
                group.permissions.set(permissions)
            else:
                group.permissions.add(*permissions.filter(codename='workspace_export'))
            self.stdout.write(f'{name}: {"created" if created else "already exists"}')
