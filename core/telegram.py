import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import parse_qsl
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from django.conf import settings


def verify_init_data(raw, *, max_age=3600):
    """Return Telegram's verified user, or reject stale/tampered Mini App data."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token or not raw or len(raw) > 8192:
        raise ValueError('Telegram Mini App is not configured or data is missing.')
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True)
        data = dict(pairs)
        if len(data) != len(pairs) or 'hash' not in data:
            raise ValueError
        supplied_hash = data.pop('hash')
        check_string = '\n'.join(f'{key}={value}' for key, value in sorted(data.items()))
        secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied_hash):
            raise ValueError
        age = time.time() - int(data['auth_date'])
        if age < -60 or age > max_age:
            raise ValueError
        user = json.loads(data['user'])
        telegram_id = user.get('id')
        if not isinstance(telegram_id, int) or isinstance(telegram_id, bool) or telegram_id <= 0:
            raise ValueError
        return user
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError('Invalid or expired Telegram Mini App data.') from exc


def bot_api(method, payload):
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is not configured.')
    body = json.dumps(payload).encode()
    request = Request(
        f'https://api.telegram.org/bot{token}/{method}',
        data=body,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(request, timeout=10) as response:
            result = json.load(response)
    except (HTTPError, URLError, ValueError):
        raise RuntimeError(f'Telegram Bot API call failed: {method}.') from None
    if not result.get('ok'):
        raise RuntimeError(f'Telegram Bot API rejected {method}.')
    return result['result']


def bot_api_file(method, fields, filename, content, content_type, *, file_field='document'):
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is not configured.')
    if len(content) > 20 * 1024 * 1024:
        raise RuntimeError('Telegram export is too large to send.')
    boundary = 'jingiskan-' + secrets.token_hex(12)
    parts = []
    for key, value in fields.items():
        parts.extend([
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode(),
            str(value).encode(), b'\r\n',
        ])
    parts.extend([
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode(),
        content, f'\r\n--{boundary}--\r\n'.encode(),
    ])
    request = Request(
        f'https://api.telegram.org/bot{token}/{method}', data=b''.join(parts),
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'}, method='POST',
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
    except (HTTPError, URLError, ValueError):
        raise RuntimeError(f'Telegram Bot API call failed: {method}.') from None
    if not result.get('ok'):
        raise RuntimeError(f'Telegram Bot API rejected {method}.')
    return result['result']
