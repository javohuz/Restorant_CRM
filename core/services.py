import calendar
from datetime import date, timedelta
from math import asin, cos, radians, sin, sqrt

from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from .models import AttendanceRecord, ShiftSchedule


def month_dates(today=None):
    today = today or timezone.localdate()
    first = today.replace(day=1)
    if first.month == 12:
        next_month = date(first.year + 1, 1, 1)
    else:
        next_month = date(first.year, first.month + 1, 1)
    return first, next_month


def local_work_date(record):
    return timezone.localtime(record.clock_in).date()


def worked_hours(record):
    if not record.clock_out:
        return 0.0
    return max(0.0, (record.clock_out - record.clock_in).total_seconds() / 3600)


def telegram_clock_message(record, action):
    if action == 'clock-in':
        return f'Clocked in at {timezone.localtime(record.clock_in):%d %b %H:%M}. Have a good shift!'
    return (
        f'Clocked out at {timezone.localtime(record.clock_out):%d %b %H:%M}. '
        f'Started at {timezone.localtime(record.clock_in):%H:%M}; worked {worked_hours(record):.1f} hours.'
    )


def display_record(record):
    start = timezone.localtime(record.clock_in)
    end = timezone.localtime(record.clock_out) if record.clock_out else None
    open_today = start.date() == timezone.localdate()
    return {
        'record': record,
        'work_date': start.date(),
        'clock_in': start,
        'clock_out': end,
        'hours': round(worked_hours(record), 1) if end else None,
        'status': _('Complete') if end else (_('On shift') if open_today else _('Missing clock-out')),
        'status_color': 'gray' if end else ('green' if open_today else 'gold'),
    }


def weekly_hours(records, today=None):
    today = today or timezone.localdate()
    first, next_month = month_dates(today)
    last_day = min(today.day, calendar.monthrange(first.year, first.month)[1])
    weeks = []
    for start_day in range(1, last_day + 1, 7):
        end_day = min(start_day + 6, last_day)
        weeks.append({'label': f'{start_day}–{end_day} {date_format(first, "M")}', 'hours': 0.0})
    for record in records:
        work_date = local_work_date(record)
        if first <= work_date < next_month and work_date <= today:
            weeks[(work_date.day - 1) // 7]['hours'] += worked_hours(record)
    maximum = max((item['hours'] for item in weeks), default=0) or 1
    for item in weeks:
        item['hours'] = round(item['hours'], 1)
        item['percent'] = max(4, round(item['hours'] / maximum * 100)) if item['hours'] else 4
    return weeks


def employee_profile_data(employee, today=None, branch=None):
    today = today or timezone.localdate()
    first, next_month = month_dates(today)
    records = AttendanceRecord.objects.filter(employee=employee)
    shifts = ShiftSchedule.objects.filter(employee=employee)
    if branch:
        records = records.filter(branch=branch)
        shifts = shifts.filter(branch=branch)
    month_records = list(records.filter(
        clock_in__date__gte=first,
        clock_in__date__lt=next_month,
    ).select_related('employee'))
    month_shifts = list(shifts.filter(
        date__gte=first, date__lt=next_month,
    ))
    attended_dates = {local_work_date(record) for record in month_records}
    past_shifts = [shift for shift in month_shifts if shift.date < today]
    missed = sum(shift.date not in attended_dates for shift in past_shifts)
    rate = round((len(past_shifts) - missed) / len(past_shifts) * 100) if past_shifts else None
    monday = today - timedelta(days=today.weekday())
    week_shifts = {shift.date: shift for shift in shifts.filter(
        date__gte=monday, date__lte=monday + timedelta(days=6),
    )}
    week_records = {local_work_date(record) for record in records.filter(
        clock_in__date__gte=monday,
        clock_in__date__lte=monday + timedelta(days=6),
    )}
    schedule = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        shift = week_shifts.get(day)
        if shift is None:
            state = _('Off')
        elif day in week_records:
            state = _('Attended')
        elif day < today:
            state = _('Missed')
        elif day == today:
            state = _('Today')
        else:
            state = _('Planned')
        schedule.append({'date': day, 'shift': shift, 'state': state, 'state_key': 'missed' if shift and day < today and day not in week_records else ''})
    recent_records = list(records.select_related('employee').order_by('-clock_in'))
    recent_dates = {local_work_date(record) for record in records.filter(
        clock_in__date__gte=today - timedelta(days=60),
    )}
    missed_rows = [
        {
            'record': None, 'work_date': shift.date, 'clock_in': None,
            'clock_out': None, 'hours': 0, 'status': _('Missed shift'),
            'status_color': 'gold',
        }
        for shift in shifts.filter(
            date__gte=today - timedelta(days=60), date__lt=today,
        ) if shift.date not in recent_dates
    ]
    history_rows = [display_record(record) for record in recent_records] + missed_rows
    history_rows.sort(key=lambda row: row['work_date'], reverse=True)
    return {
        'employee': employee,
        'month_label': date_format(today, 'F Y'),
        'total_hours': round(sum(worked_hours(record) for record in month_records), 1),
        'completed_shifts': sum(bool(record.clock_out) for record in month_records),
        'missed_shifts': missed,
        'attendance_rate': rate,
        'next_shift': shifts.filter(date__gte=today).first(),
        'weeks': weekly_hours(month_records, today),
        'schedule': schedule,
        'recent_records': history_rows,
        'open_record': records.filter(clock_out__isnull=True).first(),
    }

def branch_location_error(branch, latitude, longitude, accuracy):
    """Return a location error code, or None when the position is within the branch."""
    if branch.latitude is None or branch.longitude is None:
        return 'config'
    try:
        latitude, longitude, accuracy = float(latitude), float(longitude), float(accuracy)
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and 0 <= accuracy):
            raise ValueError
    except (TypeError, ValueError):
        return 'unavailable'
    lat1, lon1, lat2, lon2 = map(radians, (latitude, longitude, float(branch.latitude), float(branch.longitude)))
    distance = 2 * 6371000 * asin(sqrt(sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2))
    if distance - accuracy > branch.allowed_radius_m:
        return 'outside'
    if distance + accuracy > branch.allowed_radius_m:
        return 'imprecise'
    return None
