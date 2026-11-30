from functools import wraps
from datetime import timedelta
import logging
from uuid import UUID
from urllib.parse import urlencode, urlsplit

from django.contrib import messages
from django.conf import settings
from django.contrib.auth import login, logout, update_session_auth_hash
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .csv_export import attendance_csv, attendance_xlsx
from .forms import AttendanceFilterForm, BranchForm, CorrectionForm, EmployeeForm, EmployeePasswordChangeForm, LoginForm, ManualAttendanceForm, ShiftForm, overlaps_attendance
from .models import AttendanceAuditLog, AttendanceRecord, Branch, Employee, ShiftSchedule, TelegramIdentity
from .services import branch_location_error, display_record, employee_profile_data, local_work_date, month_dates, telegram_clock_message, weekly_hours, worked_hours
from .telegram import bot_api


PAGE_SIZES = (25, 50, 100)
logger = logging.getLogger(__name__)


def _notify_telegram_clock(employee, record, action):
    telegram_id = TelegramIdentity.objects.filter(user_id=employee.account_id).values_list('telegram_id', flat=True).first()
    if not telegram_id:
        return
    text = telegram_clock_message(record, action)

    def send_after_commit():
        try:
            bot_api('sendMessage', {'chat_id': telegram_id, 'text': text})
        except RuntimeError:
            logger.warning('Could not send Telegram clock notification for employee %s', employee.pk)

    transaction.on_commit(send_after_commit)


def _paginate(request, items, page_param='page', extra_query=None):
    try:
        page_size = int(request.GET.get('per_page', 25))
    except (TypeError, ValueError):
        page_size = 25
    if page_size not in PAGE_SIZES:
        page_size = 25
    page = Paginator(items, page_size).get_page(request.GET.get(page_param))
    first = max(1, min(page.number - 2, page.paginator.num_pages - 4))
    query = request.GET.copy()
    query.pop(page_param, None)
    if extra_query:
        for key, value in extra_query.items():
            query[key] = value
    return {
        'page': page,
        'page_numbers': range(first, min(first + 5, page.paginator.num_pages + 1)),
        'page_size': page_size,
        'query_string': query.urlencode(),
    }


def _login_redirect(request, admin=False):
    path = reverse('admin-login' if admin else 'login')
    return redirect(f'{path}?{urlencode({"next": request.get_full_path()})}')


WORKSPACE_PERMISSIONS = (
    'workspace_dashboard', 'workspace_time_view',
    'workspace_employees_view', 'workspace_attendance_view',
    'workspace_export', 'workspace_branches',
)


def has_workspace_access(user):
    return user.is_authenticated and (user.is_superuser or any(
        user.has_perm(f'core.{code}') for code in WORKSPACE_PERMISSIONS
    ))


def workspace_landing(user):
    choices = (
        ('workspace_dashboard', 'dashboard'), ('workspace_time_view', 'time-control'),
        ('workspace_employees_view', 'employee-list'),
        ('workspace_attendance_view', 'attendance-list'),
        ('workspace_export', 'export-page'), ('workspace_branches', 'branch-list'),
    )
    return next((name for code, name in choices if user.has_perm(f'core.{code}')), 'employee-home')


def page_permission(code):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.has_perm(f'core.{code}'):
                return HttpResponseForbidden(_('You do not have access to this page or action.'))
            return view(request, *args, **kwargs)
        return wrapped
    return decorate


def admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _login_redirect(request, admin=True)
        if not has_workspace_access(request.user):
            return HttpResponseForbidden(_('Administrator access required.'))
        request.workspace_home = workspace_landing(request.user)
        request.branches = list(Branch.objects.all() if request.user.is_superuser else request.user.allowed_branches.all())
        if not request.branches and not request.user.is_superuser:
            return HttpResponseForbidden(_('No branches are assigned to your workspace account. Ask an administrator to assign branches in Django Admin.'))
        selected = request.session.get('workspace_branch')
        request.all_branches = request.user.is_superuser and (selected == 'all' or not request.branches)
        request.branch = next((branch for branch in request.branches if str(branch.pk) == selected), None)
        if request.branch is None and not request.all_branches:
            request.branch = min(
                (branch for branch in request.branches if branch.is_active),
                key=lambda branch: branch.created_at,
                default=min(request.branches, key=lambda branch: branch.created_at),
            )
            request.session['workspace_branch'] = str(request.branch.pk)
        return view(request, *args, **kwargs)
    return wrapped


def employee_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _login_redirect(request)
        employee = Employee.objects.filter(account=request.user, is_active=True).first()
        if not employee:
            if request.user.is_staff and has_workspace_access(request.user):
                return redirect(workspace_landing(request.user))
            return HttpResponseForbidden(_('Your employee account is inactive or not linked.'))
        request.employee = employee
        return view(request, *args, **kwargs)
    return wrapped


def login_view(request, admin_only=False):
    if request.user.is_authenticated:
        if admin_only and not has_workspace_access(request.user):
            return HttpResponseForbidden(_('Administrator access required.'))
        if request.user.is_staff and not has_workspace_access(request.user):
            return HttpResponseForbidden(_('No workspace role is assigned to this account.'))
        return redirect(workspace_landing(request.user) if admin_only or request.user.is_staff else 'employee-home')
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = ''
    form = LoginForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        if admin_only and not has_workspace_access(user):
            form.add_error(None, _('This page is for administrators.'))
        elif user.is_staff and not has_workspace_access(user):
            form.add_error(None, _('This account cannot use the application admin workspace.'))
        elif not admin_only and not user.is_staff and not Employee.objects.filter(account=user, is_active=True).exists():
            form.add_error(None, _('This account has no active employee profile.'))
        else:
            login(request, user)
            target = reverse(workspace_landing(user) if admin_only or user.is_staff else 'employee-home')
            if next_url and (has_workspace_access(user) or not next_url.startswith('/admin/')):
                target = next_url
            return redirect(target)
    return render(request, 'core/login.html', {
        'form': form, 'next': next_url, 'admin_only': admin_only,
    })


@require_POST
def logout_view(request):
    logout(request)
    return redirect('login')


@employee_required
def employee_home(request):
    data = employee_profile_data(request.employee)
    pagination = _paginate(request, data['recent_records'])
    server_now = timezone.now()
    open_record = data['open_record']
    elapsed_seconds = max(0, int((server_now - open_record.clock_in).total_seconds())) if open_record else 0
    password_change_form = getattr(request, 'password_change_form', None) or EmployeePasswordChangeForm(request.user)
    return render(request, 'core/employee_home.html', {
        **data, **pagination, 'recent_records': pagination['page'].object_list,
        'admin_view': False,
        'location_configured': request.employee.branch.latitude is not None and request.employee.branch.longitude is not None,
        'server_now': server_now,
        'server_epoch_ms': round(server_now.timestamp() * 1000),
        'shift_start_epoch_ms': round(open_record.clock_in.timestamp() * 1000) if open_record else None,
        'shift_duration': f'{elapsed_seconds // 3600:02d}:{elapsed_seconds // 60 % 60:02d}:{elapsed_seconds % 60:02d}',
        'shift_hours': elapsed_seconds / 3600,
        'last_completed_shift': next((row for row in data['recent_records'] if row['clock_out']), None),
        'password_change_form': password_change_form,
        'password_dialog_open': request.user.must_change_password or password_change_form.is_bound,
    })


@employee_required
def employee_profile(request):
    target = reverse('employee-home')
    if request.GET:
        target += '?' + request.GET.urlencode()
    return redirect(target)


@employee_required
@require_POST
def employee_password_change(request):
    form = EmployeePasswordChangeForm(request.user, request.POST)
    if not form.is_valid():
        request.password_change_form = form
        return employee_home(request)

    user = form.save()
    user.must_change_password = False
    user.save(update_fields=['must_change_password'])
    update_session_auth_hash(request, user)
    messages.success(request, _('Your password was changed.'))

    identity = TelegramIdentity.objects.filter(user=user).first()
    if identity and settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_MINI_APP_URL.startswith('https://'):
        def refresh_keyboard():
            from .telegram_views import _quick_keyboard
            try:
                bot_api('sendMessage', {
                    'chat_id': identity.telegram_id,
                    'text': 'Password updated. Your quick actions are ready.',
                    'reply_markup': _quick_keyboard(user),
                })
            except RuntimeError:
                logger.warning('Could not refresh Telegram keyboard after password change')

        transaction.on_commit(refresh_keyboard)
    return redirect('employee-home')


def _employee_at_branch(request):
    branch = request.employee.branch
    error = branch_location_error(branch, request.POST.get('latitude'), request.POST.get('longitude'), request.POST.get('accuracy'))
    if not error:
        return True
    messages_by_error = {
        'config': _('This branch has no location set. Ask an administrator to configure it before clocking in or out.'),
        'unavailable': _('We could not check your location. Try again. If the problem continues, contact your administrator.'),
        'outside': _('Your reported location is outside %(branch)s. Please go to your restaurant or workspace and try again.') % {'branch': branch.name},
        'imprecise': _('Your location is not precise enough to confirm you are at the restaurant. Turn on precise location and try again.'),
    }
    messages.error(request, messages_by_error[error], extra_tags=f'location-{error}')
    return False


@employee_required
@require_POST
def clock_in(request):
    if not _employee_at_branch(request):
        return redirect('employee-home')
    try:
        with transaction.atomic():
            employee = Employee.objects.select_for_update().get(pk=request.employee.pk)
            if AttendanceRecord.objects.filter(employee=employee, clock_out__isnull=True).exists():
                messages.error(request, _('You are already clocked in.'))
                return redirect('employee-home')
            record = AttendanceRecord.objects.filter(employee=employee, work_date=timezone.localdate()).first()
            if record:
                record.clock_out = None
                record.save(update_fields=['clock_out', 'updated_at'])
            else:
                record = AttendanceRecord.objects.create(employee=employee, branch=employee.branch, clock_in=timezone.now())
            _notify_telegram_clock(employee, record, 'clock-in')
    except IntegrityError:
        messages.error(request, _('You are already clocked in.'))
    else:
        messages.success(request, _('Clock-in recorded.'))
    return redirect('employee-home')


@employee_required
@require_POST
def clock_out(request):
    if not _employee_at_branch(request):
        return redirect('employee-home')
    with transaction.atomic():
        record = AttendanceRecord.objects.select_for_update().filter(
            employee=request.employee, clock_out__isnull=True,
        ).first()
        if record is None:
            messages.error(request, _('There is no active clock-in.'))
        else:
            record.clock_out = max(timezone.now(), record.clock_in + timedelta(seconds=1))
            record.save(update_fields=['clock_out', 'updated_at'])
            _notify_telegram_clock(request.employee, record, 'clock-out')
            messages.success(request, _('Clock-out recorded.'))
    return redirect('employee-home')


@admin_required
@page_permission('workspace_dashboard')
def dashboard(request):
    today = timezone.localdate()
    first, next_month = month_dates(today)
    employees = list(Employee.objects.filter(branch__in=request.branches if request.all_branches else [request.branch]).select_related('account').order_by('name'))
    month_records = list(AttendanceRecord.objects.filter(
        branch__in=request.branches if request.all_branches else [request.branch], clock_in__date__gte=first, clock_in__date__lt=next_month,
    ).select_related('employee'))
    hours_by_employee = {employee.pk: 0.0 for employee in employees}
    for record in month_records:
        if record.employee_id in hours_by_employee:
            hours_by_employee[record.employee_id] += worked_hours(record)
    breakdown = [
        {'employee': employee, 'hours': round(hours_by_employee[employee.pk], 1)}
        for employee in employees if employee.is_active
    ]
    breakdown.sort(key=lambda item: item['hours'], reverse=True)
    maximum = max((item['hours'] for item in breakdown), default=0) or 1
    for item in breakdown:
        item['percent'] = round(item['hours'] / maximum * 100)
    scope = request.branches if request.all_branches else [request.branch]
    recent = AttendanceRecord.objects.filter(branch__in=scope).select_related('employee').order_by('-clock_in')[:6]
    return render(request, 'core/dashboard.html', {
        'branch_label': _('All branches') if request.all_branches else request.branch.name,
        'active_count': sum(employee.is_active for employee in employees),
        'open_count': AttendanceRecord.objects.filter(branch__in=scope, clock_out__isnull=True).count(),
        'completed_today': AttendanceRecord.objects.filter(branch__in=scope, clock_out__date=today).count(),
        'total_hours': round(sum(worked_hours(record) for record in month_records), 1),
        'weeks': weekly_hours(month_records, today),
        'breakdown': breakdown[:8],
        'recent_records': [display_record(record) for record in recent],
        'month_label': date_format(today, 'F Y'),
        'today': today,
    })


@admin_required
@page_permission('workspace_employees_view')
def employee_list(request):
    scope = request.branches if request.all_branches else [request.branch]
    employees = Employee.objects.filter(branch__in=scope).select_related('account').order_by('name')
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    if query:
        employees = employees.filter(
            Q(name__icontains=query) | Q(account__username__icontains=query)
        )
    if status in ('active', 'inactive'):
        employees = employees.filter(is_active=(status == 'active'))
    pagination = _paginate(request, employees)
    return render(request, 'core/employees.html', {
        **pagination, 'employees': pagination['page'].object_list,
        'query': query, 'status': status,
        'total_count': Employee.objects.filter(branch__in=scope).count(),
        'active_count': Employee.objects.filter(branch__in=scope, is_active=True).count(),
    })


@admin_required
@page_permission('workspace_employees_manage')
def employee_new(request):
    form = EmployeeForm(request.POST or None, initial={'branch': request.branch}, branches=request.branches)
    if request.method == 'POST' and form.is_valid():
        employee = form.save()
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'message': _('{name} was added.').format(name=employee.name)})
        messages.success(request, _('{name} was added.').format(name=employee.name))
        return redirect('admin-employee-profile', pk=employee.pk)
    return render(request, 'core/employee_form.html', {
        'form': form, 'title': _('Add employee'), 'employee': None,
        'return_url': reverse('employee-list'),
    })


@admin_required
@page_permission('workspace_employees_manage')
def employee_edit(request, pk):
    employee = get_object_or_404(Employee.objects.select_related('account'), pk=pk, branch__in=request.branches if request.all_branches else [request.branch])
    fallback = reverse('employee-list')
    candidate = request.POST.get('next') or request.GET.get('next') or ''
    allowed_paths = {fallback, reverse('admin-employee-profile', kwargs={'pk': employee.pk})}
    return_url = candidate if (
        candidate.startswith('/') and not candidate.startswith('//')
        and url_has_allowed_host_and_scheme(candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure())
        and urlsplit(candidate).path in allowed_paths
    ) else fallback
    old_branch_id = employee.branch_id
    form = EmployeeForm(request.POST or None, instance=employee, branches=request.branches)
    if request.method == 'POST' and form.is_valid():
        form.save()
        if employee.branch_id != old_branch_id:
            ShiftSchedule.objects.filter(employee=employee, date__gt=timezone.localdate()).update(branch=employee.branch)
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': True, 'message': _('{name} moved to {branch}.').format(name=employee.name, branch=employee.branch.name), 'navigate': reverse('employee-list')})
            messages.success(request, _('{name} moved to {branch}.').format(name=employee.name, branch=employee.branch.name))
            return redirect('employee-list')
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'message': _('{name} was updated.').format(name=employee.name)})
        messages.success(request, _('{name} was updated.').format(name=employee.name))
        return redirect(return_url)
    return render(request, 'core/employee_form.html', {
        'form': form, 'title': _('Edit {name}').format(name=employee.name), 'employee': employee,
        'return_url': return_url,
    })


@admin_required
@page_permission('workspace_employees_view')
def admin_employee_profile(request, pk):
    employee = get_object_or_404(Employee.objects.select_related('account'), pk=pk, branch__in=request.branches if request.all_branches else [request.branch])
    data = employee_profile_data(employee, branch=request.branch)
    pagination = _paginate(request, data['recent_records'])
    return render(request, 'core/admin_profile.html', {
        **data, **pagination, 'recent_records': pagination['page'].object_list,
        'admin_view': True,
    })


@admin_required
@page_permission('workspace_employees_manage')
def schedule_new(request, employee_pk):
    employee = get_object_or_404(Employee, pk=employee_pk, branch__in=request.branches if request.all_branches else [request.branch])
    form = ShiftForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        shift = form.save(commit=False)
        shift.employee = employee
        shift.branch = employee.branch
        if ShiftSchedule.objects.filter(employee=employee, date=shift.date).exists():
            form.add_error('date', _('A shift already exists on this date. Edit it instead.'))
        else:
            shift.save()
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': True, 'message': 'Shift added.'})
            messages.success(request, _('Shift added.'))
            return redirect('admin-employee-profile', pk=employee.pk)
    return render(request, 'core/shift_form.html', {
        'employee': employee, 'form': form, 'title': _('Add planned shift'),
    })


@admin_required
@page_permission('workspace_employees_manage')
def schedule_edit(request, employee_pk, pk):
    employee = get_object_or_404(Employee, pk=employee_pk, branch__in=request.branches if request.all_branches else [request.branch])
    shift = get_object_or_404(ShiftSchedule, pk=pk, employee=employee, branch=employee.branch)
    form = ShiftForm(request.POST or None, instance=shift)
    if request.method == 'POST' and form.is_valid():
        if ShiftSchedule.objects.filter(employee=employee, date=form.cleaned_data['date']).exclude(pk=shift.pk).exists():
            form.add_error('date', _('A shift already exists on this date.'))
        else:
            form.save()
            messages.success(request, _('Shift updated.'))
            return redirect('admin-employee-profile', pk=employee.pk)
    return render(request, 'core/shift_form.html', {
        'employee': employee, 'form': form, 'title': _('Edit planned shift'), 'shift': shift,
    })


@admin_required
@page_permission('workspace_employees_manage')
@require_POST
def schedule_delete(request, employee_pk, pk):
    shift = get_object_or_404(ShiftSchedule, pk=pk, employee_id=employee_pk, branch__in=request.branches if request.all_branches else [request.branch])
    shift.delete()
    messages.success(request, _('Shift removed.'))
    return redirect('admin-employee-profile', pk=employee_pk)


def _filtered_records(form, branch):
    records = AttendanceRecord.objects.all() if branch is None else AttendanceRecord.objects.filter(branch=branch)
    records = records.select_related('employee').order_by('-clock_in')
    if not form.is_valid():
        return records.none()
    filters = form.cleaned_data
    if filters.get('employee'):
        records = records.filter(employee=filters['employee'])
    if filters.get('start_date'):
        records = records.filter(clock_in__date__gte=filters['start_date'])
    if filters.get('end_date'):
        records = records.filter(clock_in__date__lte=filters['end_date'])
    return records


@admin_required
@page_permission('workspace_attendance_view')
def attendance_list(request):
    form = AttendanceFilterForm(request.GET or {}, branch=request.branch, branches=request.branches)
    pagination = _paginate(request, _filtered_records(form, request.branch))
    return render(request, 'core/attendance.html', {
        **pagination, 'form': form, 'branch_label': _('All branches') if request.all_branches else request.branch.name,
        'rows': [display_record(record) for record in pagination['page'].object_list],
    })


@admin_required
@page_permission('workspace_attendance_correct')
def attendance_correction(request, pk):
    record = get_object_or_404(AttendanceRecord.objects.select_related('employee'), pk=pk, branch__in=request.branches if request.all_branches else [request.branch])
    fallback = reverse('attendance-list')
    candidate = request.POST.get('next') or request.GET.get('next') or ''
    allowed_paths = {fallback, reverse('time-control')}
    if record.employee.branch_id == record.branch_id:
        allowed_paths.add(reverse('admin-employee-profile', kwargs={'pk': record.employee_id}))
    return_url = candidate if (
        candidate.startswith('/') and not candidate.startswith('//')
        and url_has_allowed_host_and_scheme(candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure())
        and urlsplit(candidate).path in allowed_paths
    ) else fallback
    form = CorrectionForm(request.POST or None, record=record)
    if request.method == 'POST' and form.is_valid():
        old = {
            'clock_in': timezone.localtime(record.clock_in).isoformat(),
            'clock_out': timezone.localtime(record.clock_out).isoformat() if record.clock_out else None,
        }
        new_start = form.cleaned_data['clock_in']
        new_end = form.cleaned_data['clock_out']
        new = {
            'clock_in': timezone.localtime(new_start).isoformat(),
            'clock_out': timezone.localtime(new_end).isoformat() if new_end else None,
        }
        if old == new:
            form.add_error(None, _('Change at least one time before saving.'))
        else:
            try:
                with transaction.atomic():
                    record.clock_in = new_start
                    record.clock_out = new_end
                    record.save(update_fields=['clock_in', 'clock_out', 'updated_at'])
                    AttendanceAuditLog.objects.create(
                        attendance=record, admin=request.user, old_values=old,
                        new_values=new, info=form.cleaned_data['info'],
                    )
            except IntegrityError:
                form.add_error(None, _('The correction conflicts with another open record.'))
            else:
                messages.success(request, _('Attendance corrected and audit entry saved.'))
                return redirect(return_url)
    pagination = _paginate(
        request, record.audit_logs.select_related('admin').order_by('-changed_at'),
        page_param='audit_page', extra_query={'next': return_url},
    )
    return render(request, 'core/correction.html', {
        **pagination, 'record': record, 'form': form, 'return_url': return_url,
        'audit_logs': pagination['page'].object_list,
    })


@admin_required
def export_page(request):
    form = AttendanceFilterForm(request.GET or {}, branch=request.branch, branches=request.branches)
    count = _filtered_records(form, request.branch).count()
    return render(request, 'core/export.html', {
        'form': form, 'count': count, 'query_string': request.GET.urlencode(),
    })


@admin_required
def export_download(request):
    file_format = request.GET.get('format', 'csv')
    if file_format not in ('csv', 'xlsx'):
        return HttpResponseBadRequest(_('Choose CSV or Excel format.'))
    form = AttendanceFilterForm(request.GET or {}, branch=request.branch, branches=request.branches)
    if not form.is_valid():
        messages.error(request, _('Check the export filters and try again.'))
        return redirect('export-page')
    records = _filtered_records(form, request.branch)
    return attendance_xlsx(records) if file_format == 'xlsx' else attendance_csv(records)


@admin_required
@require_POST
def select_workspace(request):
    if request.POST.get('branch') == 'all' and request.user.is_superuser:
        request.session['workspace_branch'] = 'all'
        return redirect(reverse('dashboard'))
    try:
        branch_id = UUID(request.POST.get('branch', ''))
    except (TypeError, ValueError):
        raise Http404('Branch not found')
    branch = get_object_or_404(Branch, pk=branch_id, pk__in=[item.pk for item in request.branches])
    request.session['workspace_branch'] = str(branch.pk)
    target = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}) or not target.startswith('/admin/'):
        target = reverse('dashboard')
    return redirect(target)


@admin_required
@page_permission('workspace_branches')
def branch_list(request):
    pagination = _paginate(request, Branch.objects.filter(pk__in=[branch.pk for branch in request.branches]).order_by('name'))
    return render(request, 'core/branches.html', {
        **pagination, 'branch_rows': pagination['page'].object_list,
    })


@admin_required
@page_permission('workspace_branches')
def branch_new(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden(_('Only a superuser can create a new branch.'))
    form = BranchForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        branch = form.save()
        request.session['workspace_branch'] = str(branch.pk)
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'message': f'{branch.name} was created and selected.'})
        messages.success(request, _('{name} was created and selected.').format(name=branch.name))
        return redirect('branch-list')
    return render(request, 'core/branch_form.html', {'form': form, 'title': _('Add branch')})


@admin_required
@page_permission('workspace_branches')
def branch_edit(request, pk):
    branch = get_object_or_404(Branch, pk=pk, pk__in=[item.pk for item in request.branches])
    form = BranchForm(request.POST or None, instance=branch)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('{name} was updated.').format(name=branch.name))
        return redirect('branch-list')
    return render(request, 'core/branch_form.html', {'form': form, 'title': _('Edit {name}').format(name=branch.name)})


@admin_required
@page_permission('workspace_time_view')
def time_control(request):
    if request.branch is None:
        if not request.branches:
            return redirect('branch-list')
        request.session['workspace_branch'] = str(next((branch for branch in request.branches if branch.is_active), request.branches[0]).pk)
        return redirect('time-control')
    today = timezone.localdate()
    first, next_month = month_dates(today)
    now = timezone.now()
    employees = list(Employee.objects.filter(branch=request.branch).order_by('name'))
    records = AttendanceRecord.objects.filter(branch=request.branch, employee__in=employees)
    branch_month_records = AttendanceRecord.objects.filter(
        branch=request.branch, clock_in__date__gte=first, clock_in__date__lt=next_month,
    )
    open_records = {record.employee_id: record for record in AttendanceRecord.objects.filter(employee__in=employees, clock_out__isnull=True)}
    recent_work_by_employee = {}
    for record in records.filter(Q(work_date=today) | Q(clock_out__date=today)).order_by('-clock_in'):
        recent_work_by_employee.setdefault(record.employee_id, record)
    month_hours = {employee.pk: 0.0 for employee in employees}
    for record in records.filter(clock_in__date__gte=first, clock_in__date__lt=next_month):
        hours = worked_hours(record)
        month_hours[record.employee_id] += hours
    rows = []
    for employee in employees:
        open_record = open_records.get(employee.pk)
        current_record = open_record or recent_work_by_employee.get(employee.pk)
        rows.append({
            'employee': employee, 'open_record': open_record, 'current_record': current_record,
            'work_hours': round((now - open_record.clock_in).total_seconds() / 3600, 1) if open_record else round(worked_hours(current_record), 1) if current_record else 0.0,
            'month_hours': round(month_hours[employee.pk], 1),
        })
    pagination = _paginate(request, rows)
    recent = AttendanceRecord.objects.filter(branch=request.branch).select_related('employee').order_by('-clock_in')[:8]
    return render(request, 'core/time_control.html', {
        **pagination, 'rows': pagination['page'].object_list, 'today': today,
        'active_count': sum(employee.is_active for employee in employees),
        'working_count': len(open_records),
        'month_hours': round(sum(worked_hours(record) for record in branch_month_records), 1),
        'recent_records': [display_record(record) for record in recent],
    })


@admin_required
@page_permission('workspace_time_manage')
@require_POST
def time_action(request, employee_pk, action):
    next_url = request.POST.get('next', '')
    if not (
        url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure())
        and urlsplit(next_url).path == reverse('time-control')
    ):
        next_url = reverse('time-control')
    if request.branch is None:
        return HttpResponseForbidden(_('Choose a branch to use Time Control.'))
    if action not in ('start', 'stop'):
        return HttpResponseForbidden(_('Unknown time action.'))
    if not request.branch.is_active:
        messages.error(request, _('This branch is inactive.'))
        return redirect(next_url)
    try:
        with transaction.atomic():
            employee = get_object_or_404(
                Employee.objects.select_for_update(), pk=employee_pk,
                branch=request.branch,
            )
            now = timezone.now()
            if action == 'start':
                if not employee.is_active:
                    messages.error(request, _('{name} is inactive and cannot start a shift.').format(name=employee.name))
                elif AttendanceRecord.objects.filter(employee=employee, clock_out__isnull=True).exists():
                    messages.error(request, _('{name} is already working.').format(name=employee.name))
                else:
                    record = AttendanceRecord.objects.filter(employee=employee, work_date=timezone.localdate()).first()
                    old = {'clock_in': timezone.localtime(record.clock_in).isoformat(), 'clock_out': timezone.localtime(record.clock_out).isoformat()} if record else {}
                    if record:
                        record.clock_out = None
                        record.save(update_fields=['clock_out', 'updated_at'])
                    else:
                        record = AttendanceRecord.objects.create(employee=employee, branch=request.branch, clock_in=now)
                    AttendanceAuditLog.objects.create(
                        attendance=record, admin=request.user, old_values=old,
                        new_values={'clock_in': timezone.localtime(record.clock_in).isoformat(), 'clock_out': None},
                        info='Resumed by administrator in Time Control.' if old else 'Started by administrator in Time Control.',
                    )
                    messages.success(request, _('Started work for {name}.').format(name=employee.name))
            else:
                record = AttendanceRecord.objects.select_for_update().filter(
                    employee=employee, clock_out__isnull=True,
                ).first()
                if record is None:
                    messages.error(request, _('{name} has no open shift.').format(name=employee.name))
                else:
                    record.clock_out = max(now, record.clock_in + timedelta(seconds=1))
                    record.save(update_fields=['clock_out', 'updated_at'])
                    AttendanceAuditLog.objects.create(
                        attendance=record, admin=request.user,
                        old_values={'clock_in': timezone.localtime(record.clock_in).isoformat(), 'clock_out': None},
                        new_values={'clock_in': timezone.localtime(record.clock_in).isoformat(), 'clock_out': timezone.localtime(record.clock_out).isoformat()},
                        info='Stopped by administrator in Time Control.',
                    )
                    messages.success(request, _('Stopped work for {name}.').format(name=employee.name))
    except IntegrityError:
        messages.error(request, _('That time action conflicted with another change. Please refresh and try again.'))
    return redirect(next_url)


@admin_required
@page_permission('workspace_time_manage')
def time_entry_new(request):
    if request.branch is None:
        return HttpResponseForbidden(_('Choose a branch to add time.'))
    if not request.branch.is_active:
        messages.error(request, _('Select an active branch before adding time.'))
        return redirect('time-control')
    initial = {}
    if request.GET.get('employee'):
        initial['employee'] = request.GET['employee']
    form = ManualAttendanceForm(request.POST or None, branch=request.branch, initial=initial)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                Employee.objects.select_for_update().get(pk=data['employee'].pk, branch=request.branch)
                if overlaps_attendance(data['employee'], data['clock_in'], data['clock_out']):
                    form.add_error(None, _('These times overlap another attendance record.'))
                    return render(request, 'core/time_entry_form.html', {'form': form})
                record = AttendanceRecord.objects.create(
                    employee=data['employee'], branch=request.branch,
                    clock_in=data['clock_in'], clock_out=data['clock_out'],
                )
                AttendanceAuditLog.objects.create(
                    attendance=record, admin=request.user, old_values={},
                    new_values={
                        'clock_in': timezone.localtime(record.clock_in).isoformat(),
                        'clock_out': timezone.localtime(record.clock_out).isoformat() if record.clock_out else None,
                    },
                    info=data['info'],
                )
        except IntegrityError:
            form.add_error(None, _('This record conflicts with another open shift. Please refresh and try again.'))
        else:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': True, 'message': 'Attendance was added with an audit entry.'})
            messages.success(request, _('Attendance was added with an audit entry.'))
            return redirect('time-control')
    return render(request, 'core/time_entry_form.html', {'form': form})


def csrf_failure(request, reason=''):
    return render(request, 'core/csrf_retry.html', status=403)
