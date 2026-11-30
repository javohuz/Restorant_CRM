from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction

from datetime import datetime, timedelta

from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import AttendanceRecord, Branch, Employee, Position, ShiftSchedule, User
from .positions import position_label


def overlaps_attendance(employee, start, end, exclude_pk=None):
    records = AttendanceRecord.objects.filter(employee=employee)
    if exclude_pk:
        records = records.exclude(pk=exclude_pk)
    for record in records.only('clock_in', 'clock_out'):
        if (end is None or record.clock_in < end) and (record.clock_out is None or start < record.clock_out):
            return True
    return False


class LoginForm(AuthenticationForm):
    username = forms.CharField(label=_('Username'), widget=forms.TextInput(attrs={'autocomplete': 'username'}))
    password = forms.CharField(label=_('Password'), widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))


class EmployeePasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_password'].label = _('Current password')
        self.fields['new_password2'].label = _('Confirm new password')


class EmployeeForm(forms.ModelForm):
    NEW_POSITION = '__new__'
    username = forms.CharField(max_length=150, label=_('Login username'))
    email = forms.EmailField(required=False, label=_('Email (optional)'))
    position = forms.ChoiceField(label=_('Position'), required=False)
    new_position = forms.CharField(label=_('New position'), required=False, max_length=100)
    password = forms.CharField(
        required=False, label=_('Password'),
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )

    class Meta:
        model = Employee
        fields = ['name', 'branch', 'position', 'is_active']

    def __init__(self, *args, **kwargs):
        branches = kwargs.pop('branches', None)
        super().__init__(*args, **kwargs)
        self.fields['branch'].queryset = Branch.objects.filter(is_active=True, pk__in=[branch.pk for branch in branches]).order_by('name') if branches is not None else Branch.objects.filter(is_active=True).order_by('name')
        self.fields['name'].label = _('Name')
        self.fields['branch'].label = _('Branch')
        self.fields['is_active'].label = _('Active')
        positions = list(Position.objects.values_list('name', flat=True))
        defaults = ['Manager', 'Cashier', 'Chef', 'Cleaner', 'Waiter']
        positions.sort(key=lambda name: (0, defaults.index(name)) if name in defaults else (1, name.casefold()))
        if self.instance.pk and self.instance.position and self.instance.position.casefold() not in {
            name.casefold() for name in positions
        }:
            positions.append(self.instance.position)
        self.fields['position'].choices = [('', _('Select a position'))] + [(name, position_label(name)) for name in positions] + [
            (self.NEW_POSITION, _('+ Add new position')),
        ]
        account = self.instance.account if self.instance.pk else None
        if account:
            self.fields['username'].initial = account.username
            self.fields['email'].initial = account.email
            if account.is_staff:
                for field_name in ('username', 'email', 'password'):
                    self.fields[field_name].disabled = True
                self.fields['password'].help_text = _('Administrator account credentials are managed in Django Admin.')
        if not account or not account.is_staff:
            self.fields['password'].help_text = (
                _('Leave blank to keep the current password.') if account else _('At least 8 characters. No other rules.')
            )

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        existing = User.objects.filter(username__iexact=username).first()
        if existing and (not self.instance.pk or existing.pk != self.instance.account_id):
            raise ValidationError(_('This username is already in use.'))
        return username

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip() or None
        if email:
            existing = User.objects.filter(email__iexact=email).first()
            if existing and (not self.instance.pk or existing.pk != self.instance.account_id):
                raise ValidationError(_('This email is already in use.'))
        return email

    def clean_password(self):
        password = self.cleaned_data.get('password', '')
        if not password and (not self.instance.pk or not self.instance.account_id):
            raise ValidationError(_('Set a password for the employee.'))
        if password:
            if not self.instance.pk or not self.instance.account_id:
                if len(password) < 8:
                    raise ValidationError(_('Use at least 8 characters.'))
            else:
                validate_password(password)
        return password

    def clean(self):
        data = super().clean()
        if data.get('position') == self.NEW_POSITION:
            name = ' '.join((data.get('new_position') or '').split())
            if not name:
                self.add_error('new_position', 'Enter the new position name.')
            else:
                data['new_position'] = name
        if not self.instance._state.adding and data.get('branch') and data['branch'].pk != Employee.objects.get(pk=self.instance.pk).branch_id:
            if AttendanceRecord.objects.filter(employee=self.instance, clock_out__isnull=True).exists():
                self.add_error('branch', 'Stop this employee’s open shift before moving branches.')
        return data

    @transaction.atomic
    def save(self, commit=True):
        if not commit:
            raise ValueError('Employee accounts must be saved with commit=True.')
        employee = super().save(commit=False)
        if self.cleaned_data['position'] == self.NEW_POSITION:
            position, _ = Position.objects.get_or_create(
                name__iexact=self.cleaned_data['new_position'],
                defaults={'name': self.cleaned_data['new_position']},
            )
            employee.position = position.name
        account = employee.account or User()
        if not account.is_staff:
            account.username = self.cleaned_data['username']
            account.email = self.cleaned_data['email']
            account.is_active = employee.is_active
        if self.cleaned_data['password']:
            account.set_password(self.cleaned_data['password'])
            account.must_change_password = True
        account.save()
        employee.account = account
        employee.save()
        return employee


class AttendanceFilterForm(forms.Form):
    employee = forms.ModelChoiceField(queryset=Employee.objects.none(), required=False, label=_('Employee'))
    start_date = forms.DateField(required=False, label=_('Start date'), widget=forms.DateInput(attrs={'type': 'date'}))
    end_date = forms.DateField(required=False, label=_('End date'), widget=forms.DateInput(attrs={'type': 'date'}))

    def __init__(self, *args, branch=None, branches=None, **kwargs):
        super().__init__(*args, **kwargs)
        if branch:
            self.fields['employee'].queryset = Employee.objects.filter(branch=branch).order_by('name')
        elif branches is not None:
            self.fields['employee'].queryset = Employee.objects.filter(branch__in=branches).order_by('name')

    def clean(self):
        data = super().clean()
        if data.get('start_date') and data.get('end_date') and data['start_date'] > data['end_date']:
            raise ValidationError(_('End date must be on or after start date.'))
        return data


class CorrectionForm(forms.Form):
    clock_in = forms.DateTimeField(label=_('Clock in'), widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))
    clock_out = forms.DateTimeField(label=_('Clock out'), required=False, widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'))
    info = forms.CharField(label=_('Info (optional)'), required=False, widget=forms.Textarea(attrs={'rows': 3}), max_length=1000)

    def __init__(self, *args, record=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.record = record
        if record and not self.is_bound:
            self.initial['clock_in'] = record.clock_in
            self.initial['clock_out'] = record.clock_out

    def clean(self):
        data = super().clean()
        start, end = data.get('clock_in'), data.get('clock_out')
        if start and end and end <= start:
            self.add_error('clock_out', 'Clock-out must be after clock-in.')
        if self.record and end is None and AttendanceRecord.objects.filter(
            employee=self.record.employee, clock_out__isnull=True,
        ).exclude(pk=self.record.pk).exists():
            self.add_error('clock_out', 'This employee already has another open record.')
        if self.record and start and overlaps_attendance(self.record.employee, start, end, self.record.pk):
            self.add_error(None, 'These times overlap another attendance record.')
        if self.record and start and AttendanceRecord.objects.filter(
            employee=self.record.employee, work_date=timezone.localtime(start).date(),
        ).exclude(pk=self.record.pk).exists():
            self.add_error(None, 'This employee already has an attendance record for that date.')
        return data


class BranchForm(forms.ModelForm):
    class Meta:
        model = Branch
        fields = ['name', 'address', 'latitude', 'longitude', 'allowed_radius_m', 'default_start_time', 'is_active']
        widgets = {'default_start_time': forms.TimeInput(attrs={'type': 'time'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['allowed_radius_m'].required = False
        for name, label in {'name': _('Name'), 'address': _('Address'), 'latitude': _('Latitude'), 'longitude': _('Longitude'), 'allowed_radius_m': _('Allowed radius (metres)'), 'default_start_time': _('Default start time'), 'is_active': _('Active')}.items():
            self.fields[name].label = label

    def clean(self):
        data = super().clean()
        if data.get('allowed_radius_m') is None and not self.has_error('allowed_radius_m'):
            data['allowed_radius_m'] = 100
        if data.get('latitude') is not None and not -90 <= data['latitude'] <= 90:
            self.add_error('latitude', _('Latitude must be between -90 and 90.'))
        if data.get('longitude') is not None and not -180 <= data['longitude'] <= 180:
            self.add_error('longitude', _('Longitude must be between -180 and 180.'))
        if (data.get('latitude') is None) != (data.get('longitude') is None):
            raise ValidationError(_('Enter both latitude and longitude to enable location checks.'))
        if data.get('allowed_radius_m') is not None and data['allowed_radius_m'] < 10:
            self.add_error('allowed_radius_m', 'Use at least 10 metres.')
        return data

    def clean_is_active(self):
        active = self.cleaned_data['is_active']
        if self.instance.pk and not active and self.instance.employees.exists():
            raise ValidationError(_('Move employees to another branch before deactivating this one.'))
        return active


class ManualAttendanceForm(forms.Form):
    employee = forms.ModelChoiceField(queryset=Employee.objects.none(), label=_('Employee'))
    date = forms.DateField(label=_('Date'), widget=forms.DateInput(attrs={'type': 'date'}))
    start_time = forms.TimeField(label=_('Start time'), widget=forms.TimeInput(attrs={'type': 'time'}))
    end_time = forms.TimeField(label=_('End time'), required=False, widget=forms.TimeInput(attrs={'type': 'time'}), help_text=_('Leave blank only if the shift is still in progress.'))
    info = forms.CharField(label=_('Info (optional)'), required=False, max_length=1000, widget=forms.Textarea(attrs={'rows': 3}), help_text=_('Add a note if it helps explain this entry.'))

    def __init__(self, *args, branch, **kwargs):
        super().__init__(*args, **kwargs)
        self.branch = branch
        self.fields['employee'].queryset = Employee.objects.filter(branch=branch, is_active=True).order_by('name')
        if not self.is_bound:
            self.initial.setdefault('date', timezone.localdate())
            self.initial.setdefault('start_time', branch.default_start_time)

    def clean(self):
        data = super().clean()
        employee = data.get('employee')
        day, start_time, end_time = data.get('date'), data.get('start_time'), data.get('end_time')
        if not all((employee, day, start_time)):
            return data
        zone = timezone.get_current_timezone()
        start = timezone.make_aware(datetime.combine(day, start_time), zone)
        end_day = day + timedelta(days=1) if end_time and end_time <= start_time else day
        end = timezone.make_aware(datetime.combine(end_day, end_time), zone) if end_time else None
        now = timezone.now()
        if start > now or (end and end > now):
            self.add_error('date', 'A recorded time cannot be in the future.')
        if not end and day < timezone.localdate():
            self.add_error('end_time', 'Enter an end time for a past shift.')
        if overlaps_attendance(employee, start, end):
            self.add_error(None, 'These times overlap another attendance record.')
        if AttendanceRecord.objects.filter(employee=employee, work_date=day).exists():
            self.add_error(None, 'This employee already has a record for that date. Review and edit it instead.')
        data['clock_in'] = start
        data['clock_out'] = end
        return data


class ShiftForm(forms.ModelForm):
    class Meta:
        model = ShiftSchedule
        fields = ['date', 'start_time', 'end_time']
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}),
            'start_time': forms.TimeInput(attrs={'type': 'time'}),
            'end_time': forms.TimeInput(attrs={'type': 'time'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].label = _('Date')
        self.fields['start_time'].label = _('Start time')
        self.fields['end_time'].label = _('End time')
