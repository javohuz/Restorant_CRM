import hmac
import json
import logging
import time
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_POST

from .forms import LoginForm
from .csv_export import attendance_csv, attendance_xlsx
from .models import AttendanceRecord, Branch, Employee, TelegramIdentity
from .services import branch_location_error, month_dates, telegram_clock_message, worked_hours
from .team_report import employee_hours_png, team_report_data, team_report_png
from .telegram import bot_api, bot_api_file, verify_init_data
from .views import has_workspace_access, workspace_landing

logger = logging.getLogger(__name__)
PENDING_SECONDS = 900
LOCATION_REQUEST_SECONDS = 180
WORKSPACE_DESTINATIONS = {
    'time': ('workspace_time_view', 'time-control'),
    'attendance': ('workspace_attendance_view', 'attendance-list'),
    'employees': ('workspace_employees_view', 'employee-list'),
    'export': ('workspace_export', 'export-page'),
}
DESTINATIONS = {'profile', 'clock-in', 'clock-out', *WORKSPACE_DESTINATIONS}
QUICK_ACTIONS = (
    ('Open', ''),
    ('Clock in', 'clock-in'),
    ('Clock out', 'clock-out'),
    ('My hours', 'my-hours'),
    ("Today's summary", 'today-summary'),
    ('Export', 'export'),
    ('Team report', 'team-report'),
)
EXPORT_PERIODS = {'week': 'Last 7 days', 'month': 'Last 30 days', 'previous-month': 'Previous calendar month', 'all': 'All time'}
EXPORT_FORMATS = {'csv': 'CSV', 'xlsx': 'Excel'}


def _destination(user, requested=''):
    if user.must_change_password and Employee.objects.filter(account=user, is_active=True).exists():
        return reverse('employee-home')
    if requested == 'profile' and Employee.objects.filter(account=user, is_active=True).exists():
        return reverse('employee-home')
    if requested in ('clock-in', 'clock-out') and Employee.objects.filter(account=user, is_active=True).exists():
        return reverse('employee-home') + '?clock=' + requested.removeprefix('clock-') + '#today-shift'
    workspace = WORKSPACE_DESTINATIONS.get(requested)
    if workspace and has_workspace_access(user) and user.has_perm(f'core.{workspace[0]}'):
        return reverse(workspace[1])
    return reverse(workspace_landing(user) if has_workspace_access(user) else 'employee-home')


def _may_enter(user):
    return user.is_active and (
        has_workspace_access(user) or Employee.objects.filter(account=user, is_active=True).exists()
    )


def _record_telegram_sign_in(identity, user, request):
    identity.last_signed_in_user = user
    identity.last_signed_in_at = timezone.now()
    identity.save(update_fields=['last_signed_in_user', 'last_signed_in_at'])
    request.session['telegram_verified_id'] = identity.telegram_id


def _quick_actions(user):
    actions = [('Open', '')]
    if user and user.must_change_password:
        return actions
    if user and _may_enter(user):
        if Employee.objects.filter(account=user, is_active=True).exists():
            actions.extend(QUICK_ACTIONS[1:4])
        workspace = has_workspace_access(user) and (user.is_superuser or user.allowed_branches.exists())
        if workspace and (user.has_perm('core.workspace_dashboard') or user.has_perm('core.workspace_attendance_view')):
            actions.append(("Today's summary", 'today-summary'))
            actions.append(('Team report', 'team-report'))
        if workspace and user.has_perm('core.workspace_export'):
            actions.insert(2 if len(actions) > 1 else 1, ('Export', 'export'))
    return actions


def _quick_keyboard(user):
    buttons = [{'text': label} for label, _ in _quick_actions(user)]
    return {
        'keyboard': [buttons[index:index + 2] for index in range(0, len(buttons), 2)],
        'resize_keyboard': True,
        'is_persistent': True,
    }


def _clear_clock_request(telegram_id):
    TelegramIdentity.objects.filter(telegram_id=telegram_id).update(
        pending_clock_action='', pending_clock_requested_at=None, pending_clock_user=None,
    )


def _location_keyboard():
    return {
        'keyboard': [
            [{'text': 'Share current location', 'request_location': True}],
            [{'text': 'Back to menu'}],
        ],
        'resize_keyboard': True,
        'is_persistent': True,
    }


def _request_clock_location(telegram_id, action, user):
    employee = Employee.objects.filter(account=user, is_active=True).select_related('branch').first()
    if not employee:
        return
    if employee.branch.latitude is None or employee.branch.longitude is None:
        _clear_clock_request(telegram_id)
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': 'Your branch has no location set. Ask an administrator to configure it.', 'reply_markup': _quick_keyboard(user)})
        return
    TelegramIdentity.objects.filter(telegram_id=telegram_id, user=user).update(
        pending_clock_action=action, pending_clock_requested_at=timezone.now(), pending_clock_user=user,
    )
    bot_api('sendMessage', {
        'chat_id': telegram_id,
        'text': f'To clock {"in" if action == "clock-in" else "out"}, tap Share current location below. This request expires in 3 minutes.',
        'reply_markup': _location_keyboard(),
    })


def _handle_clock_location(telegram_id, user, location):
    if user and user.must_change_password:
        _clear_clock_request(telegram_id)
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': 'Open the Mini App and change your temporary password first.', 'reply_markup': _quick_keyboard(user)})
        return
    identity = TelegramIdentity.objects.filter(telegram_id=telegram_id, user=user).first()
    action = identity.pending_clock_action if identity else ''
    employee = Employee.objects.filter(account=user, is_active=True).select_related('branch').first() if user and _may_enter(user) else None
    if (action not in ('clock-in', 'clock-out') or not employee or
            identity.pending_clock_user_id != user.pk):
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': 'Tap Clock in or Clock out first.', 'reply_markup': _quick_keyboard(user)})
        return
    if not identity.pending_clock_requested_at or identity.pending_clock_requested_at < timezone.now() - timedelta(seconds=LOCATION_REQUEST_SECONDS):
        _clear_clock_request(telegram_id)
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': 'Location request expired. Tap Clock in or Clock out again.', 'reply_markup': _quick_keyboard(user)})
        return
    error = branch_location_error(
        employee.branch, location.get('latitude'), location.get('longitude'),
        location.get('horizontal_accuracy', 0),
    )
    if error:
        details = {
            'config': 'Your branch has no location set. Contact your administrator.',
            'unavailable': 'Telegram could not provide a valid location. Please try again.',
            'outside': f'You are outside {employee.branch.name}. Go to your restaurant and try again, or tap Back to menu.',
            'imprecise': 'Your location is not precise enough. Enable precise location and try again.',
        }
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': details[error], 'reply_markup': _location_keyboard()})
        return
    claimed = TelegramIdentity.objects.filter(
        pk=identity.pk, user=user, pending_clock_action=action,
        pending_clock_requested_at=identity.pending_clock_requested_at, pending_clock_user=user,
    ).update(pending_clock_action='', pending_clock_requested_at=None, pending_clock_user=None)
    if not claimed:
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': 'This location request was already used. Tap Clock in or Clock out again.', 'reply_markup': _quick_keyboard(user)})
        return
    with transaction.atomic():
        employee = Employee.objects.select_for_update().get(pk=employee.pk)
        open_record = AttendanceRecord.objects.select_for_update().filter(employee=employee, clock_out__isnull=True).first()
        if action == 'clock-in':
            if open_record:
                text = f'Already working. Started at {timezone.localtime(open_record.clock_in):%d %b %H:%M}.'
            else:
                now = timezone.now()
                record = AttendanceRecord.objects.select_for_update().filter(employee=employee, work_date=timezone.localdate()).first()
                if record:
                    record.clock_out = None
                    record.save(update_fields=['clock_out', 'updated_at'])
                else:
                    record = AttendanceRecord.objects.create(employee=employee, branch=employee.branch, clock_in=now)
                text = telegram_clock_message(record, 'clock-in')
        elif open_record is None:
            text = 'There is no active shift to clock out of.'
        else:
            open_record.clock_out = max(timezone.now(), open_record.clock_in + timedelta(seconds=1))
            open_record.save(update_fields=['clock_out', 'updated_at'])
            text = telegram_clock_message(open_record, 'clock-out')
    bot_api('sendMessage', {'chat_id': telegram_id, 'text': text, 'reply_markup': _quick_keyboard(user)})


def _bot_branches(user):
    return Branch.objects.all() if user.is_superuser else user.allowed_branches.all()


def _bot_action_text(user, destination):
    today = timezone.localdate()
    if destination == 'my-hours':
        employee = Employee.objects.get(account=user, is_active=True)
        first, next_month = month_dates(today)
        records = AttendanceRecord.objects.filter(employee=employee, work_date__gte=first, work_date__lt=next_month)
        completed = sum(worked_hours(record) for record in records if record.clock_out)
        open_record = AttendanceRecord.objects.filter(employee=employee, clock_out__isnull=True).first()
        running = max(0, (timezone.now() - open_record.clock_in).total_seconds() / 3600) if open_record else 0
        status = f'Working now · {running:.1f}h so far' if open_record else 'Not working now'
        return f'{employee.name} · {today:%B %Y}\nCompleted hours: {completed:.1f}h\n{status}'
    branches = _bot_branches(user)
    records = list(AttendanceRecord.objects.filter(branch__in=branches, work_date=today))
    completed = [record for record in records if record.clock_out]
    hours = sum(worked_hours(record) for record in completed)
    working = list(AttendanceRecord.objects.filter(
        branch__in=branches, clock_out__isnull=True,
    ).select_related('employee').order_by('employee__name'))
    names = ', '.join(record.employee.name for record in working[:10])
    if len(working) > 10:
        names += f' +{len(working) - 10} more'
    return (
        f'Today · {today:%d %b %Y}\nWorking now: {len(working)}'
        + (f' ({names})' if names else '')
        + f'\nCompleted shifts: {len(completed)}\nCompleted hours: {hours:.1f}h'
    )


def _export_records(user, period):
    today = timezone.localdate()
    records = AttendanceRecord.objects.filter(branch__in=_bot_branches(user))
    if period == 'week':
        first = today - timedelta(days=6)
        records = records.filter(work_date__gte=first, work_date__lte=today)
        label = f'last-7-days-{today:%Y-%m-%d}'
    elif period == 'month':
        first = today - timedelta(days=29)
        records = records.filter(work_date__gte=first, work_date__lte=today)
        label = f'last-30-days-{today:%Y-%m-%d}'
    elif period == 'previous-month':
        last_month = today.replace(day=1) - timedelta(days=1)
        first = last_month.replace(day=1)
        records = records.filter(work_date__gte=first, work_date__lte=last_month)
        label = f'{first:%Y-%m}'
    elif period == 'all':
        label = 'all-time'
    else:
        raise ValueError('Invalid export period')
    return records, label


def _export_period_keyboard():
    return {'inline_keyboard': [
        [{'text': label, 'callback_data': f'exp:{period}'}]
        for period, label in EXPORT_PERIODS.items()
    ]}


def _export_format_keyboard(period):
    return {'inline_keyboard': [[
        {'text': f'Download {label}', 'callback_data': f'exp:{period}:{extension}'}
        for extension, label in EXPORT_FORMATS.items()
    ]]}


def _handle_bot_callback(callback):
    callback_id = callback.get('id')
    sender = callback.get('from') or {}
    chat = (callback.get('message') or {}).get('chat') or {}
    telegram_id = sender.get('id')
    if not callback_id or not isinstance(telegram_id, int) or chat.get('type') != 'private' or chat.get('id') != telegram_id:
        return
    identity = TelegramIdentity.objects.select_related('user').filter(telegram_id=telegram_id).first()
    user = identity.user if identity else None
    permitted = user and not user.must_change_password and _may_enter(user) and has_workspace_access(user) and user.has_perm('core.workspace_export')
    parts = str(callback.get('data') or '').split(':')
    if not permitted or len(parts) not in (2, 3) or parts[0] != 'exp' or parts[1] not in EXPORT_PERIODS or (len(parts) == 3 and parts[2] not in EXPORT_FORMATS):
        bot_api('answerCallbackQuery', {'callback_query_id': callback_id, 'text': 'This export is no longer available. Send /menu.', 'show_alert': True})
        return
    bot_api('answerCallbackQuery', {'callback_query_id': callback_id})
    period = parts[1]
    if len(parts) == 2:
        bot_api('sendMessage', {
            'chat_id': telegram_id,
            'text': f'{EXPORT_PERIODS[period]} selected. Choose a file format:',
            'reply_markup': _export_format_keyboard(period),
        })
        return
    extension = parts[2]
    records, label = _export_records(user, period)
    if not records.exists():
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': f'No attendance records for {EXPORT_PERIODS[period].lower()}.'})
        return
    response = attendance_xlsx(records) if extension == 'xlsx' else attendance_csv(records)
    try:
        bot_api_file('sendDocument', {'chat_id': telegram_id, 'caption': f'Attendance · {EXPORT_PERIODS[period]}'},
                     f'attendance-{label}.{extension}', response.content, response['Content-Type'])
    except RuntimeError:
        bot_api('sendMessage', {'chat_id': telegram_id, 'text': 'Could not send the export. Try a shorter period or use the website.'})


@ensure_csrf_cookie
def mini_app(request):
    destination = request.GET.get('destination', '')
    destination = destination if destination in DESTINATIONS else ''
    fallback_url = reverse('login')
    if request.user.is_authenticated and _may_enter(request.user):
        fallback_url = _destination(request.user, destination)
    return render(request, 'core/telegram_app.html', {
        'destination': destination,
        'fallback_url': fallback_url,
    })


@require_POST
def mini_app_auth(request):
    if not settings.TELEGRAM_BOT_TOKEN:
        return JsonResponse({'error': 'Telegram sign-in is unavailable. Use regular sign in.'}, status=503)
    try:
        telegram_user = verify_init_data(request.POST.get('init_data', ''))
    except ValueError:
        return JsonResponse({'error': 'Telegram verification failed. Reopen the Mini App from the bot.'}, status=403)

    telegram_id = telegram_user['id']
    identity, _ = TelegramIdentity.objects.get_or_create(telegram_id=telegram_id)
    identity.username = str(telegram_user.get('username') or '')[:64]
    identity.first_name = str(telegram_user.get('first_name') or '')[:128]
    identity.last_name = str(telegram_user.get('last_name') or '')[:128]
    identity.save(update_fields=['username', 'first_name', 'last_name', 'last_seen_at'])
    destination = request.POST.get('destination', '')
    destination = destination if destination in DESTINATIONS else ''
    if identity.user_id:
        user = identity.user
        if not _may_enter(user):
            return JsonResponse({'error': _('This account is inactive. Contact an administrator.')}, status=403)
        login(request, user)
        _record_telegram_sign_in(identity, user, request)
        return JsonResponse({'redirect': _destination(user, destination)})

    request.session['telegram_pending_id'] = telegram_id
    request.session['telegram_pending_at'] = int(time.time())
    request.session['telegram_destination'] = destination
    return JsonResponse({'redirect': reverse('telegram-link')})


def mini_app_link(request):
    telegram_id = request.session.get('telegram_pending_id')
    pending_at = request.session.get('telegram_pending_at', 0)
    if not telegram_id or int(time.time()) - pending_at > PENDING_SECONDS:
        return HttpResponseForbidden(_('Telegram session expired. Reopen the Mini App from the bot.'))

    attempts_key = f'telegram-link-attempts:{telegram_id}'
    if request.method == 'POST' and cache.get(attempts_key, 0) >= 5:
        return HttpResponse(_('Too many attempts. Try again in 15 minutes.'), status=429)

    form = LoginForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        if not _may_enter(user):
            form.add_error(None, _('This account cannot access the application. Ask an administrator.'))
        else:
            try:
                with transaction.atomic():
                    identity = TelegramIdentity.objects.select_for_update().get(telegram_id=telegram_id)
                    if identity.user_id and identity.user_id != user.pk:
                        form.add_error(None, _('This Telegram account is already linked to another account.'))
                    elif TelegramIdentity.objects.filter(user=user).exclude(pk=identity.pk).exists():
                        form.add_error(None, _('This account is already linked to another Telegram account.'))
                    else:
                        identity.user = user
                        identity.pending_clock_action = ''
                        identity.pending_clock_requested_at = None
                        identity.pending_clock_user = None
                        identity.save(update_fields=['user', 'pending_clock_action', 'pending_clock_requested_at', 'pending_clock_user', 'last_seen_at'])
            except (TelegramIdentity.DoesNotExist, IntegrityError):
                form.add_error(None, _('Account linking failed. Reopen the Mini App and try again.'))
            if not form.errors:
                destination = request.session.get('telegram_destination', '')
                cache.delete(attempts_key)
                login(request, user)
                _record_telegram_sign_in(identity, user, request)
                for key in ('telegram_pending_id', 'telegram_pending_at', 'telegram_destination'):
                    request.session.pop(key, None)
                if settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_MINI_APP_URL.startswith('https://'):
                    try:
                        bot_api('sendMessage', {
                            'chat_id': telegram_id,
                            'text': 'Account connected. Your quick actions are ready below.',
                            'reply_markup': _quick_keyboard(user),
                        })
                    except RuntimeError:
                        logger.warning('Could not refresh Telegram quick actions after account linking')
                return redirect(_destination(user, destination))
    if request.method == 'POST' and form.errors:
        if not cache.add(attempts_key, 1, 900):
            cache.incr(attempts_key)
    return render(request, 'core/telegram_link.html', {'form': form})


@require_POST
def mini_app_switch(request):
    telegram_id = request.session.get('telegram_verified_id')
    if telegram_id is None or not request.user.is_authenticated:
        return HttpResponseForbidden(_('Open the Mini App from Telegram to switch accounts.'))
    with transaction.atomic():
        identity = TelegramIdentity.objects.select_for_update().filter(
            telegram_id=telegram_id, user=request.user,
        ).first()
        if identity is None:
            return HttpResponseForbidden(_('This Telegram account is no longer linked to your user.'))
        identity.user = None
        identity.pending_clock_action = ''
        identity.pending_clock_requested_at = None
        identity.pending_clock_user = None
        identity.save(update_fields=['user', 'pending_clock_action', 'pending_clock_requested_at', 'pending_clock_user'])
    logout(request)
    if settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_MINI_APP_URL.startswith('https://'):
        try:
            bot_api('sendMessage', {
                'chat_id': telegram_id,
                'text': 'Account disconnected. Tap Open and sign in with another website account.',
                'reply_markup': _quick_keyboard(None),
            })
        except RuntimeError:
            logger.warning('Could not refresh Telegram keyboard after account switch')
    return redirect('telegram-mini-app')


@csrf_exempt
@require_POST
def bot_webhook(request):
    secret = settings.TELEGRAM_WEBHOOK_SECRET
    supplied = request.headers.get('X-Telegram-Bot-Api-Secret-Token', '')
    if not secret or not hmac.compare_digest(secret, supplied):
        return HttpResponseForbidden()
    try:
        update = json.loads(request.body)
        if update.get('callback_query'):
            _handle_bot_callback(update['callback_query'])
            return JsonResponse({'ok': True})
        message = update.get('message') or {}
        chat = message.get('chat') or {}
        sender = message.get('from') or {}
        if chat.get('type') != 'private' or not isinstance(sender.get('id'), int) or chat.get('id') != sender['id']:
            return JsonResponse({'ok': True})
        message_text = str(message.get('text') or '').strip()
        if not message_text and not message.get('location'):
            return JsonResponse({'ok': True})
        identity, _ = TelegramIdentity.objects.get_or_create(telegram_id=sender['id'])
        identity.username = str(sender.get('username') or '')[:64]
        identity.first_name = str(sender.get('first_name') or '')[:128]
        identity.last_name = str(sender.get('last_name') or '')[:128]
        identity.save(update_fields=['username', 'first_name', 'last_name', 'last_seen_at'])
        if message.get('location'):
            _handle_clock_location(sender['id'], identity.user, message['location'])
            return JsonResponse({'ok': True})
        base = settings.TELEGRAM_MINI_APP_URL.rstrip('/') + '/'
        if not base.startswith('https://'):
            return JsonResponse({'ok': True})
        user = identity.user
        command = message_text.split(' ', 1)[0].split('@', 1)[0].lower()
        if command == '/switch':
            _clear_clock_request(sender['id'])
            if identity.user_id:
                identity.user = None
                identity.save(update_fields=['user'])
            bot_api('sendMessage', {
                'chat_id': chat['id'],
                'text': 'Account disconnected. Tap Open and sign in with another website account.',
                'reply_markup': _quick_keyboard(None),
            })
        elif command in ('/cancel',) or message_text.casefold() in ('back to menu', 'cancel'):
            _clear_clock_request(sender['id'])
            bot_api('sendMessage', {
                'chat_id': chat['id'], 'text': 'Clock action cancelled. Choose an action below.',
                'reply_markup': _quick_keyboard(user),
            })
        elif command in ('/start', '/menu', '/help') or message_text.casefold() == 'help':
            _clear_clock_request(sender['id'])
            text = (
                'Open the Mini App and change your temporary password to enable quick actions.'
                if user and user.must_change_password else
                'Use Open to connect your existing account. Then send /menu to refresh your quick actions.'
                if not user or not _may_enter(user) else
                'Choose an action below. Send /menu whenever your access changes.'
            )
            bot_api('sendMessage', {
                'chat_id': chat['id'], 'text': text, 'reply_markup': _quick_keyboard(user),
            })
        else:
            action = next(
                ((label, destination) for label, destination in _quick_actions(user)
                 if label.casefold() == message_text.casefold() or (label == 'Open' and message_text.casefold() == 'open app')),
                None,
            )
            if action is None:
                bot_api('sendMessage', {
                    'chat_id': chat['id'],
                    'text': 'Open the Mini App and change your temporary password first.' if user and user.must_change_password else 'Choose an available action below.',
                    'reply_markup': _quick_keyboard(user),
                })
            else:
                label, destination = action
                if destination not in ('clock-in', 'clock-out'):
                    _clear_clock_request(sender['id'])
                if destination in ('clock-in', 'clock-out'):
                    _request_clock_location(sender['id'], destination, user)
                elif destination == 'my-hours':
                    employee = Employee.objects.get(account=user, is_active=True)
                    content = employee_hours_png(employee)
                    try:
                        bot_api_file('sendPhoto', {
                            'chat_id': chat['id'],
                            'caption': _bot_action_text(user, 'my-hours'),
                        }, f'my-hours-{timezone.localdate():%Y-%m}.png', content, 'image/png', file_field='photo')
                    except RuntimeError:
                        bot_api('sendMessage', {'chat_id': chat['id'], 'text': 'Could not send your image report. Please try again later.'})
                elif destination == 'today-summary':
                    bot_api('sendMessage', {'chat_id': chat['id'], 'text': _bot_action_text(user, destination)})
                elif destination == 'export':
                    bot_api('sendMessage', {
                        'chat_id': chat['id'], 'text': 'Choose the attendance period to export:',
                        'reply_markup': _export_period_keyboard(),
                    })
                elif destination == 'team-report':
                    try:
                        data = team_report_data(_bot_branches(user))
                        content = team_report_png(data)
                        bot_api_file('sendPhoto', {
                            'chat_id': chat['id'],
                            'caption': f"Team report · {data['month']} · {data['total_hours']:.1f}h completed",
                        }, f"team-report-{data['today']:%Y-%m}.png", content, 'image/png', file_field='photo')
                    except RuntimeError:
                        bot_api('sendMessage', {'chat_id': chat['id'], 'text': 'Could not send the report. Please try again later.'})
                else:
                    url = base + ('?' + urlencode({'destination': destination}) if destination else '')
                    bot_api('sendMessage', {
                        'chat_id': chat['id'], 'text': f'Tap below to open {label.lower()}.',
                        'reply_markup': {'inline_keyboard': [[{
                            'text': 'Open workspace' if not destination else label,
                            'web_app': {'url': url},
                        }]]},
                    })
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, IntegrityError):
        logger.error('Telegram webhook processing failed')
        return JsonResponse({'ok': False}, status=500)
    return JsonResponse({'ok': True})
