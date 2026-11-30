import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.telegram import bot_api
from core.models import TelegramIdentity
from core.telegram_views import _quick_keyboard, _may_enter


class Command(BaseCommand):
    help = 'Configure the Telegram webhook and Mini App menu after HTTPS deployment.'

    def add_arguments(self, parser):
        parser.add_argument('--refresh-keyboards', action='store_true', help='Send updated quick actions to linked Telegram accounts.')

    def handle(self, *args, **options):
        base = settings.TELEGRAM_MINI_APP_URL.rstrip('/') + '/'
        parts = urlsplit(base)
        secret = settings.TELEGRAM_WEBHOOK_SECRET
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError('Set TELEGRAM_BOT_TOKEN to the rotated bot token.')
        if parts.scheme != 'https' or not parts.netloc or not parts.path.endswith('/telegram/'):
            raise CommandError('TELEGRAM_MINI_APP_URL must be your public HTTPS URL ending in /telegram/.')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', secret):
            raise CommandError('Set TELEGRAM_WEBHOOK_SECRET to a random URL-safe value.')
        bot_api('setWebhook', {
            'url': base + 'webhook/',
            'secret_token': secret,
            'allowed_updates': ['message', 'callback_query'],
        })
        bot_api('setChatMenuButton', {
            'menu_button': {'type': 'web_app', 'text': 'Open', 'web_app': {'url': base}},
        })
        bot_api('setMyCommands', {'commands': [
            {'command': 'start', 'description': 'Open the workspace'},
            {'command': 'menu', 'description': 'Show quick actions'},
            {'command': 'switch', 'description': 'Use a different website account'},
            {'command': 'help', 'description': 'How to use this bot'},
        ]})
        self.stdout.write(self.style.SUCCESS('Telegram webhook, menu button, and commands configured.'))
        if options['refresh_keyboards']:
            linked = 0
            pending = 0
            for identity in TelegramIdentity.objects.select_related('user'):
                if identity.user_id and not _may_enter(identity.user):
                    continue
                is_linked = bool(identity.user_id)
                bot_api('sendMessage', {
                    'chat_id': identity.telegram_id,
                    'text': (
                        'Quick actions updated. Choose an action below, or send /menu anytime.'
                        if is_linked else
                        'To show your quick actions, tap Open and sign in to your existing account once. Then send /menu.'
                    ),
                    'reply_markup': _quick_keyboard(identity.user if is_linked else None),
                })
                if is_linked:
                    linked += 1
                else:
                    pending += 1
            self.stdout.write(self.style.SUCCESS(f'Refreshed {linked} linked and {pending} pending account(s).'))
