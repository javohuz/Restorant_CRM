from collections import defaultdict
from datetime import timedelta
from io import BytesIO

from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from .models import AttendanceRecord, Employee
from .services import month_dates, weekly_hours, worked_hours


def team_report_data(branches, today=None):
    today = today or timezone.localdate()
    first, next_month = month_dates(today)
    records = list(
        AttendanceRecord.objects.filter(
            branch__in=branches, work_date__gte=first, work_date__lt=next_month,
            clock_out__isnull=False,
        ).select_related('employee')
    )
    totals = defaultdict(float)
    names = {}
    for record in records:
        totals[record.employee_id] += worked_hours(record)
        names[record.employee_id] = record.employee.name
    top_employees = sorted(
        ((names[pk], round(hours, 1)) for pk, hours in totals.items()),
        key=lambda row: (-row[1], row[0].casefold()),
    )[:8]
    last_seven = list(AttendanceRecord.objects.filter(
        branch__in=branches, work_date__gte=today - timedelta(days=6),
        work_date__lte=today, clock_out__isnull=False,
    ).select_related('employee'))
    recent_totals = defaultdict(float)
    recent_names = {}
    for record in last_seven:
        recent_totals[record.employee_id] += worked_hours(record)
        recent_names[record.employee_id] = record.employee.name
    recent_leaders = sorted(recent_totals, key=lambda pk: (-recent_totals[pk], recent_names[pk].casefold()))
    return {
        'month': first.strftime('%B %Y'),
        'today': today,
        'active_employees': Employee.objects.filter(branch__in=branches, is_active=True).count(),
        'working_now': AttendanceRecord.objects.filter(branch__in=branches, clock_out__isnull=True).count(),
        'completed_shifts': len(records),
        'total_hours': round(sum(totals.values()), 1),
        'last_seven_hours': round(sum(worked_hours(record) for record in last_seven), 1),
        'last_seven_workers': len(recent_totals),
        'last_seven_names': [recent_names[pk] for pk in recent_leaders[:3]],
        'weeks': weekly_hours(records, today),
        'top_employees': top_employees,
    }


def team_report_png(data):
    width, height = 1160, 1050
    image = Image.new('RGB', (width, height), '#0e1b30')
    draw = ImageDraw.Draw(image)
    title = ImageFont.load_default(size=42)
    heading = ImageFont.load_default(size=25)
    body = ImageFont.load_default(size=21)
    caption = ImageFont.load_default(size=17)
    white, muted, blue, green = '#f5f9ff', '#a8bddb', '#7eb5ff', '#65d9ac'

    draw.rounded_rectangle((36, 36, width - 36, height - 36), radius=28, fill='#172841', outline='#315077', width=2)
    draw.text((76, 72), 'Jingiskan  /  Team report', font=title, fill=white)
    draw.text((78, 132), f"{data['month']}  ·  generated {data['today']:%d %b %Y}", font=body, fill=muted)

    metrics = [
        ('ACTIVE EMPLOYEES', str(data['active_employees'])),
        ('WORKING NOW', str(data['working_now'])),
        ('COMPLETED SHIFTS', str(data['completed_shifts'])),
        ('TOTAL HOURS', f"{data['total_hours']:.1f}h"),
    ]
    for index, (label, value) in enumerate(metrics):
        x = 76 + index * 252
        draw.rounded_rectangle((x, 194, x + 228, 310), radius=18, fill='#203754')
        draw.text((x + 18, 211), label, font=caption, fill=muted)
        draw.text((x + 18, 244), value, font=heading, fill=white)

    draw.text((76, 350), 'Hours by week', font=heading, fill=white)
    draw.text((76, 388), f"Last 7 days: {data['last_seven_hours']:.1f}h", font=body, fill=green)
    recent_names = ', '.join(data['last_seven_names']) if data['last_seven_names'] else 'No completed shifts'
    recent_line = f"Worked last 7 days: {data['last_seven_workers']} people · {recent_names}"
    while draw.textbbox((0, 0), recent_line, font=caption)[2] > 990:
        recent_line = recent_line[:-4].rstrip() + '...'
    draw.text((76, 416), recent_line, font=caption, fill=muted)
    chart_left, chart_top, chart_right, chart_bottom = 82, 444, 1074, 664
    draw.line((chart_left, chart_bottom, chart_right, chart_bottom), fill='#426184', width=2)
    weeks = data['weeks']
    maximum = max((week['hours'] for week in weeks), default=0) or 1
    slot = (chart_right - chart_left) / max(len(weeks), 1)
    for index, week in enumerate(weeks):
        x = int(chart_left + slot * index + slot / 2)
        bar_height = int(172 * week['hours'] / maximum)
        if bar_height:
            draw.rounded_rectangle((x - 35, chart_bottom - bar_height, x + 35, chart_bottom), radius=12, fill=blue)
        label = f"{week['hours']:.1f}h"
        draw.text((x - draw.textbbox((0, 0), label, font=caption)[2] / 2, chart_bottom - bar_height - 27), label, font=caption, fill=white)
        week_label = week['label'].replace('–', '-')
        draw.text((x - draw.textbbox((0, 0), week_label, font=caption)[2] / 2, chart_bottom + 12), week_label, font=caption, fill=muted)

    draw.text((76, 730), 'Top employees this month', font=heading, fill=white)
    if not data['top_employees']:
        draw.text((78, 783), 'No completed shifts this month.', font=body, fill=muted)
    for index, (name, hours) in enumerate(data['top_employees']):
        x = 78 + (index // 4) * 502
        y = 783 + (index % 4) * 52
        draw.text((x, y), f'{index + 1}.  {name[:24]}', font=body, fill=white)
        draw.text((x + 360, y), f'{hours:.1f}h', font=body, fill=blue)

    draw.text((78, 980), 'Completed shifts only · Open shifts appear in Working now', font=caption, fill=muted)
    output = BytesIO()
    image.save(output, format='PNG', optimize=True)
    return output.getvalue()


def employee_hours_png(employee, today=None):
    """Render one employee's current-month hours for their linked Telegram chat."""
    today = today or timezone.localdate()
    first, next_month = month_dates(today)
    records = list(AttendanceRecord.objects.filter(
        employee=employee, work_date__gte=first, work_date__lt=next_month,
    ).order_by('-clock_in'))
    completed = [record for record in records if record.clock_out]
    open_record = next((record for record in records if not record.clock_out), None)
    total = sum(worked_hours(record) for record in completed)
    last_week = sum(worked_hours(record) for record in completed if record.work_date >= today - timedelta(days=6))
    weeks = weekly_hours(completed, today)

    width, height = 900, 680
    image = Image.new('RGB', (width, height), '#0e1b30')
    draw = ImageDraw.Draw(image)
    title = ImageFont.load_default(size=37)
    heading = ImageFont.load_default(size=25)
    body = ImageFont.load_default(size=20)
    small = ImageFont.load_default(size=16)
    white, muted, blue, green = '#f5f9ff', '#a8bddb', '#7eb5ff', '#65d9ac'
    draw.rounded_rectangle((28, 28, 872, 652), radius=26, fill='#172841', outline='#315077', width=2)
    draw.text((60, 55), 'Jingiskan  /  My hours', font=title, fill=white)
    draw.text((62, 113), f'{first:%B %Y}  ·  {today:%d %b %Y}', font=body, fill=muted)
    name = employee.name
    while draw.textbbox((0, 0), name, font=heading)[2] > 770:
        name = name[:-4].rstrip() + '...'
    draw.text((62, 158), name, font=heading, fill=white)

    for x, label, value in (
        (62, 'MONTH HOURS', f'{total:.1f}h'),
        (326, 'LAST 7 DAYS', f'{last_week:.1f}h'),
        (590, 'SHIFTS', str(len(completed))),
    ):
        draw.rounded_rectangle((x, 215, x + 246, 326), radius=16, fill='#203754')
        draw.text((x + 16, 231), label, font=small, fill=muted)
        draw.text((x + 16, 262), value, font=title, fill=white)

    draw.text((62, 354), 'Hours by week', font=heading, fill=white)
    chart_left, chart_right, chart_bottom = 70, 830, 567
    draw.line((chart_left, chart_bottom, chart_right, chart_bottom), fill='#426184', width=2)
    maximum = max((week['hours'] for week in weeks), default=0) or 1
    slot = (chart_right - chart_left) / max(len(weeks), 1)
    for index, week in enumerate(weeks):
        x = int(chart_left + slot * (index + 0.5))
        bar_height = int(145 * week['hours'] / maximum)
        if bar_height:
            draw.rounded_rectangle((x - 29, chart_bottom - bar_height, x + 29, chart_bottom), radius=10, fill=blue)
        label = f"{week['hours']:.1f}h"
        draw.text((x - draw.textbbox((0, 0), label, font=small)[2] / 2, chart_bottom - bar_height - 24), label, font=small, fill=white)
        week_label = week['label'].replace('–', '-')
        draw.text((x - draw.textbbox((0, 0), week_label, font=small)[2] / 2, chart_bottom + 12), week_label, font=small, fill=muted)

    status = 'Working now' if open_record else 'Not working now'
    if open_record:
        elapsed = max(0, (timezone.now() - open_record.clock_in).total_seconds() / 3600)
        status += f'  ·  started {timezone.localtime(open_record.clock_in):%H:%M}  ·  {elapsed:.1f}h so far'
    draw.text((62, 618), status, font=body, fill=green if open_record else muted)
    output = BytesIO()
    image.save(output, format='PNG', optimize=True)
    return output.getvalue()
