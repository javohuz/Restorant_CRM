import csv
from datetime import date, datetime
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .services import worked_hours


EXPORT_HEADERS = (
    'Employee Name', 'Username', 'Work Date', 'Clock-in Time',
    'Clock-out Time', 'Branch', 'Hours', 'Status',
)


def _safe_cell(value):
    text = str(value)
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) else text


def _rows(records):
    yield EXPORT_HEADERS
    for record in records.select_related('employee__account', 'branch').order_by('clock_in'):
        start = timezone.localtime(record.clock_in)
        end = timezone.localtime(record.clock_out) if record.clock_out else None
        yield (
            _safe_cell(record.employee.name),
            _safe_cell(record.employee.account.username if record.employee.account else ''),
            record.work_date.isoformat(),
            start.strftime('%Y-%m-%d %H:%M:%S'),
            end.strftime('%Y-%m-%d %H:%M:%S') if end else '',
            _safe_cell(record.branch.name),
            round(worked_hours(record), 2) if end else '',
            'Completed' if end else 'Open',
        )


def attendance_csv(records):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="attendance.csv"'
    response.write('\ufeff')
    writer = csv.writer(response)
    writer.writerows(_rows(records))
    return response


def _xlsx_response(rows, filename):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Attendance'
    for row in rows:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, datetime):
                cell.number_format = 'yyyy-mm-dd hh:mm:ss'
            elif isinstance(cell.value, date):
                cell.number_format = 'yyyy-mm-dd'
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.fill = PatternFill('solid', fgColor='2459A6')
        cell.font = Font(bold=True, color='FFFFFF')
    for column, width in {'A': 24, 'B': 20, 'C': 16, 'D': 23, 'E': 23, 'F': 22, 'G': 12, 'H': 14}.items():
        sheet.column_dimensions[column].width = width
    output = BytesIO()
    workbook.save(output)
    response = HttpResponse(output.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def attendance_xlsx(records):
    def excel_rows():
        for index, row in enumerate(_rows(records)):
            if index == 0:
                yield row
                continue
            values = list(row)
            values[2] = date.fromisoformat(values[2])
            values[3] = datetime.strptime(values[3], '%Y-%m-%d %H:%M:%S')
            values[4] = datetime.strptime(values[4], '%Y-%m-%d %H:%M:%S') if values[4] else None
            yield values
    return _xlsx_response(excel_rows(), 'attendance.xlsx')
