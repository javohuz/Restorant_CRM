import os
import secrets
from datetime import datetime, time, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import AttendanceRecord, Branch, Employee, ShiftSchedule, User


class Command(BaseCommand):
    help = 'Create local demo accounts, shifts, and attendance. DEBUG only; rotates demo passwords.'

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('Demo data can only be created when DJANGO_DEBUG=true.')

        admin_password = secrets.token_urlsafe(16)
        employee_password = secrets.token_urlsafe(16)
        today = timezone.localdate()
        first = today.replace(day=1)
        zone = timezone.get_current_timezone()
        people = [
            ('staff 1', 'Floor service', time(9), time(17), True, 'Main Restaurant'),
            ('staff 2', 'Kitchen', time(12), time(20), True, 'Branch 2'),
            ('Farida Karimova', 'Front of house', time(8), time(16), True, 'Main Restaurant'),
            ('Aziz Rahmonov', 'Evening service', time(18), time(2), True, 'Branch 2'),
            ('Malika Saidova', 'Former team member', time(9), time(17), False, 'Branch 3'),
            ('Diyor Ismoilov', 'Service', time(10), time(18), True, 'Branch 3'),
        ]
        usernames = ['staff1', 'staff2', 'farida', 'aziz', 'malika', 'diyor']

        with transaction.atomic():
            branches = {
                name: Branch.objects.get_or_create(name=name)[0]
                for name in ('Main Restaurant', 'Branch 2', 'Branch 3')
            }
            admin, _ = User.objects.get_or_create(username='demo_admin')
            admin.is_staff = admin.is_superuser = admin.is_active = True
            admin.set_password(admin_password)
            admin.save()

            for (name, position, start_time, end_time, active, branch_name), username in zip(people, usernames):
                branch = branches[branch_name]
                account, _ = User.objects.get_or_create(username=username)
                account.is_staff = account.is_superuser = False
                account.is_active = active
                account.set_password(employee_password)
                account.save()
                employee, _ = Employee.objects.update_or_create(
                    account=account,
                    defaults={'name': name, 'position': position, 'is_active': active, 'branch': branch},
                )
                if not active:
                    continue
                day = first
                while day <= today + timedelta(days=7):
                    if day.weekday() < 5:
                        ShiftSchedule.objects.update_or_create(
                            employee=employee, date=day,
                            defaults={'start_time': start_time, 'end_time': end_time, 'branch': branch},
                        )
                        missed_sample = username == 'staff2' and day == today - timedelta(days=2)
                        if day < today and not missed_sample:
                            start = timezone.make_aware(datetime.combine(day, start_time), zone)
                            end_day = day + timedelta(days=1) if end_time <= start_time else day
                            end = timezone.make_aware(datetime.combine(end_day, end_time), zone)
                            AttendanceRecord.objects.get_or_create(
                                employee=employee, work_date=day,
                                defaults={'clock_in': start, 'clock_out': end, 'branch': branch},
                            )
                    day += timedelta(days=1)
                # This command owns only the named demo people and their sample data.
                ShiftSchedule.objects.filter(employee=employee).update(branch=branch)
                AttendanceRecord.objects.filter(employee=employee).update(branch=branch)

        credentials = Path(settings.BASE_DIR) / '.demo-credentials'
        credentials.write_text(
            'LOCAL DEVELOPMENT ACCOUNTS — NOT FOR PRODUCTION\n'
            f'Admin (app + Django Admin): demo_admin / {admin_password}\n'
            f'Employees (staff1, staff2, farida, aziz, diyor): {employee_password}\n'
            'Inactive example: malika (cannot sign in)\n'
            'Running seed_demo again rotates these demo passwords.\n'
        )
        os.chmod(credentials, 0o600)
        self.stdout.write(self.style.SUCCESS('Demo users and records are ready. Read .demo-credentials for login details.'))
