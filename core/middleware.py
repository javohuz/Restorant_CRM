import re
import base64

from django.conf import settings
from django.contrib.auth import login, logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from .models import Employee, TelegramIdentity


class NgrokAssetInliningMiddleware:
    """Keep the development Mini App usable when ngrok intercepts static requests."""

    _asset_tag = re.compile(
        r'<link\s+rel="stylesheet"\s+href="/static/core/(?P<css>[\w-]+\.css)(?:\?[^"]*)?"\s*/?>'
        r'|<script\s+src="/static/core/(?P<js>[\w-]+\.js)(?:\?[^"]*)?"\s+defer></script>'
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            not request.get_host().split(':')[0].endswith('.ngrok-free.dev')
            or response.streaming
            or not response.get('Content-Type', '').startswith('text/html')
        ):
            return response

        asset_dir = settings.BASE_DIR / 'core' / 'static' / 'core'

        def inline(match):
            filename = match.group('css') or match.group('js')
            path = asset_dir / filename
            if not path.is_file():
                return match.group(0)
            content = path.read_text(encoding='utf-8')
            if match.group('css'):
                return f'<style>\n{content}\n</style>'
            # Inline classic scripts ignore `defer`; modules wait for HTML parsing.
            return f'<script type="module">\n{content}\n</script>'

        html = response.content.decode(response.charset)
        html = self._asset_tag.sub(inline, html)
        icon_url = '/static/core/mee-checklist-clock-original.png'
        if icon_url in html:
            icon_data = base64.b64encode((asset_dir / 'mee-checklist-clock-original.png').read_bytes()).decode('ascii')
            html = html.replace(icon_url, f'data:image/png;base64,{icon_data}')
        response.content = html.encode(response.charset)
        if response.has_header('Content-Length'):
            response['Content-Length'] = len(response.content)
        return response


class TelegramAccountSyncMiddleware:
    """Keep Telegram verified sessions aligned with the current admin link."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        telegram_id = request.session.get('telegram_verified_id')
        if telegram_id is None or request.path in {
            reverse('telegram-auth'), reverse('telegram-link'), reverse('telegram-webhook'),
        }:
            return self.get_response(request)

        from .telegram_views import _may_enter

        identity = TelegramIdentity.objects.select_related('user').filter(telegram_id=telegram_id).first()
        user = identity.user if identity else None
        if user is None or not _may_enter(user):
            logout(request)
            return redirect('telegram-mini-app') if request.path != reverse('telegram-mini-app') else self.get_response(request)

        if request.user.pk != user.pk:
            login(request, user)
            request.session['telegram_verified_id'] = telegram_id
            identity.last_signed_in_user = user
            identity.last_signed_in_at = timezone.now()
            identity.save(update_fields=['last_signed_in_user', 'last_signed_in_at'])
            if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                return redirect('telegram-mini-app')
        return self.get_response(request)


class EmployeePasswordChangeMiddleware:
    """Keep temporary-password accounts on their profile until they change it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.must_change_password:
            allowed_paths = {
                reverse('employee-home'), reverse('employee-password-change'),
                reverse('logout'), reverse('admin-logout'),
                reverse('telegram-mini-app'), reverse('telegram-auth'),
                reverse('telegram-link'), reverse('telegram-switch'),
                reverse('telegram-webhook'), reverse('set_language'),
            }
            if request.path not in allowed_paths and Employee.objects.filter(account=user, is_active=True).exists():
                return redirect('employee-home')
        return self.get_response(request)
