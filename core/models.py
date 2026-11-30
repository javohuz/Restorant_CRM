import uuid
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

class UserManager(BaseUserManager):
    def create_user(self, username, password=None, **extra_fields):
        if not username:
            raise ValueError('Username is required')
        email = extra_fields.pop('email', None)
        user = self.model(
            username=username,
            email=self.normalize_email(email) if email else None,
            **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, username, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if not extra_fields['is_staff'] or not extra_fields['is_superuser']:
            raise ValueError('A superuser must have staff and superuser access')
        return self.create_user(username, password, **extra_fields)

class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = models.CharField(max_length=150, unique=True)
    email = models.EmailField(unique=True, null=True, blank=True)
    must_change_password = models.BooleanField(default=False, help_text=_('Require this employee to change a temporary password before using the app.'))
    allowed_branches = models.ManyToManyField('Branch', verbose_name=_('Allowed branches'), blank=True, related_name='workspace_users', help_text=_('Branches this user may access in the workspace. Superusers can access all branches.'))
    USERNAME_FIELD = 'username'
    REQUIRED_FIELDS = []
    objects = UserManager()

    def set_password(self, raw_password):
        super().set_password(raw_password)
        if raw_password is not None and not self._state.adding and Employee.objects.filter(account_id=self.pk).exists():
            self.must_change_password = True

    def clean(self):
        super().clean()
        # AbstractUser turns an omitted email into an empty string. With a
        # unique email column, that would allow only one user without email.
        self.email = self.email or None


class TelegramIdentity(models.Model):
    telegram_id = models.BigIntegerField(_('Telegram ID'), unique=True)
    user = models.OneToOneField(User, verbose_name=_('Current linked user'), null=True, blank=True, on_delete=models.SET_NULL, related_name='telegram_identity', help_text=_('This account opens from the Telegram ID. Change it here or use Switch account in the Mini App.'))
    last_signed_in_user = models.ForeignKey(User, verbose_name=_('Last signed in as'), null=True, blank=True, on_delete=models.SET_NULL, related_name='telegram_sign_ins')
    last_signed_in_at = models.DateTimeField(_('Last Telegram sign-in'), null=True, blank=True)
    pending_clock_action = models.CharField(max_length=10, blank=True)
    pending_clock_requested_at = models.DateTimeField(null=True, blank=True)
    pending_clock_user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    username = models.CharField(_('Username'), max_length=64, blank=True)
    first_name = models.CharField(_('First name'), max_length=128, blank=True)
    last_name = models.CharField(_('Last name'), max_length=128, blank=True)
    created_at = models.DateTimeField(_('Created at'), auto_now_add=True)
    last_seen_at = models.DateTimeField(_('Last seen at'), auto_now=True)

    class Meta:
        verbose_name = _('Telegram identity')
        verbose_name_plural = _('Telegram identities')

    def __str__(self):
        return f'{self.telegram_id} · {self.user or _("Pending")}'

class Branch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(_('Name'), max_length=120, unique=True)
    address = models.CharField(_('Address'), max_length=240, blank=True)
    latitude = models.DecimalField(_('Latitude'), max_digits=9, decimal_places=6, null=True, blank=True, help_text=_('Restaurant latitude, for example 41.311081.'))
    longitude = models.DecimalField(_('Longitude'), max_digits=9, decimal_places=6, null=True, blank=True, help_text=_('Restaurant longitude, for example 69.240562.'))
    allowed_radius_m = models.PositiveIntegerField(_('Allowed radius (metres)'), default=100, help_text=_('Maximum distance from the restaurant in metres for employee clock actions.'))
    default_start_time = models.TimeField(_('Default start time'), default='09:00')
    is_active = models.BooleanField(_('Active'), default=True)
    created_at = models.DateTimeField(_('Created at'), auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = _('Branch')
        verbose_name_plural = _('Branches')
        permissions = [
            ('workspace_dashboard', _('View workspace dashboard')),
            ('workspace_time_view', _('View time control')),
            ('workspace_time_manage', _('Start, stop, and add work time')),
            ('workspace_employees_view', _('View employees and schedules')),
            ('workspace_employees_manage', _('Manage employees and schedules')),
            ('workspace_attendance_view', _('View attendance')),
            ('workspace_attendance_correct', _('Correct attendance')),
            ('workspace_export', _('Export attendance CSV')),
            ('workspace_branches', _('Manage branches')),
        ]

    def __str__(self):
        return self.name


class Position(models.Model):
    name = models.CharField(_('Name'), max_length=100)

    class Meta:
        ordering = ['name']
        verbose_name = _('Position')
        verbose_name_plural = _('Positions')
        constraints = [models.UniqueConstraint(Lower('name'), name='unique_position_name_ci')]

    def __str__(self):
        return self.name


class Employee(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.OneToOneField(
        User, verbose_name=_('Account'), on_delete=models.SET_NULL, null=True, blank=True,
        related_name='employee_profile',
    )
    branch = models.ForeignKey(Branch, verbose_name=_('Branch'), on_delete=models.PROTECT, related_name='employees')
    name = models.CharField(_('Name'), max_length=160)
    position = models.CharField(_('Position'), max_length=100, blank=True)
    is_active = models.BooleanField(_('Active'), default=True)
    created_at = models.DateTimeField(_('Created at'), auto_now_add=True)

    class Meta:
        verbose_name = _('Employee')
        verbose_name_plural = _('Employees')

    def clean(self):
        if not self._state.adding and self.branch_id:
            previous = Employee.objects.filter(pk=self.pk).values_list('branch_id', flat=True).first()
            if previous and previous != self.branch_id and self.attendance_records.filter(clock_out__isnull=True).exists():
                raise ValidationError({'branch': _('Stop this employee’s open shift before moving branches.')})

    def __str__(self):
        return self.name

class ShiftSchedule(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee = models.ForeignKey(Employee, verbose_name=_('Employee'), on_delete=models.CASCADE, related_name='shifts')
    branch = models.ForeignKey(Branch, verbose_name=_('Branch'), on_delete=models.PROTECT, related_name='shifts')
    date = models.DateField(_('Date'))
    start_time = models.TimeField(_('Start time'))
    end_time = models.TimeField(_('End time'))

    class Meta:
        constraints = [models.UniqueConstraint(fields=['employee', 'date'], name='one_shift_per_employee_day')]
        ordering = ['date', 'start_time']
        verbose_name = _('Shift schedule')
        verbose_name_plural = _('Shift schedules')

    def __str__(self):
        return f'{self.employee.name} · {self.date}'

class AttendanceRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee = models.ForeignKey(Employee, verbose_name=_('Employee'), on_delete=models.PROTECT, related_name='attendance_records')
    branch = models.ForeignKey(Branch, verbose_name=_('Branch'), on_delete=models.PROTECT, related_name='attendance_records')
    clock_in = models.DateTimeField(_('Clock in'), default=timezone.now)
    work_date = models.DateField(_('Work date'), editable=False)
    merged_segments = models.JSONField(_('Merged segments'), default=list, editable=False)
    clock_out = models.DateTimeField(_('Clock out'), null=True, blank=True)
    created_at = models.DateTimeField(_('Created at'), auto_now_add=True)
    updated_at = models.DateTimeField(_('Updated at'), auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['employee', 'work_date'], name='one_attendance_per_employee_day'),
            models.UniqueConstraint(fields=['employee'], condition=Q(clock_out__isnull=True), name='one_open_record_per_employee'),
            models.CheckConstraint(condition=Q(clock_out__isnull=True) | Q(clock_out__gt=F('clock_in')), name='clock_out_after_clock_in'),
        ]
        ordering = ['-clock_in']
        verbose_name = _('Attendance record')
        verbose_name_plural = _('Attendance records')

    def save(self, *args, **kwargs):
        self.work_date = timezone.localtime(self.clock_in).date()
        if kwargs.get('update_fields') is not None and 'clock_in' in kwargs['update_fields']:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'work_date'}
        super().save(*args, **kwargs)

class AttendanceAuditLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attendance = models.ForeignKey(AttendanceRecord, verbose_name=_('Attendance record'), on_delete=models.PROTECT, related_name='audit_logs')
    admin = models.ForeignKey(User, verbose_name=_('Administrator'), on_delete=models.PROTECT)
    old_values = models.JSONField(_('Previous values'))
    new_values = models.JSONField(_('New values'))
    info = models.TextField(_('Info'), blank=True)
    changed_at = models.DateTimeField(_('Changed at'), auto_now_add=True)

    class Meta:
        verbose_name = _('Attendance audit log')
        verbose_name_plural = _('Attendance audit logs')
