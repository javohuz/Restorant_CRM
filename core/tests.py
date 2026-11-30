from datetime import datetime, time, timedelta
import hashlib
import hmac
import json
import time as clock_time
from io import BytesIO
from urllib.parse import urlencode
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image

from .forms import EmployeeForm
from .models import AttendanceAuditLog, AttendanceRecord, Branch, Employee, Position, ShiftSchedule, TelegramIdentity, User
from .services import worked_hours
from .team_report import team_report_data, team_report_png


class UserAdminOptionalEmailTests(TestCase):
    def test_two_admin_users_can_be_created_without_email(self):
        owner = User.objects.create_superuser(username='owner', password='OwnerPassword2026!')
        self.client.force_login(owner)

        for username in ('ando', 'atsuto'):
            response = self.client.post(reverse('admin:core_user_add'), {
                'username': username,
                'email': '',
                'password1': 'UniquePassword2026!',
                'password2': 'UniquePassword2026!',
                'is_staff': 'on',
                'is_superuser': 'on',
                '_save': 'Save',
            })
            self.assertEqual(response.status_code, 302)
            self.assertIsNone(User.objects.get(username=username).email)


class EmployeePasswordChangeTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(name='Password Test Branch')
        self.user = User.objects.create_user(username='password-worker', password='TemporaryPass2026!')
        Employee.objects.create(account=self.user, branch=self.branch, name='Password Worker')

    def test_new_employee_and_admin_reset_require_change(self):
        form = EmployeeForm(data={
            'name': 'New Worker', 'branch': str(self.branch.pk), 'position': '',
            'username': 'new-password-worker', 'email': '', 'password': 'TemporaryPass2026!',
            'is_active': 'on',
        })
        self.assertTrue(form.is_valid(), form.errors)
        new_employee = form.save()
        self.assertTrue(new_employee.account.must_change_password)

        self.user.set_password('AdminResetPass2026!')
        self.user.save()
        self.assertTrue(User.objects.get(pk=self.user.pk).must_change_password)

        admin_created_user = User.objects.create_user(username='admin-created-worker', password='AdminTempPass2026!')
        admin.site._registry[Employee].save_model(
            None, Employee(account=admin_created_user, branch=self.branch, name='Admin Created Worker'), None, False,
        )
        self.assertTrue(User.objects.get(pk=admin_created_user.pk).must_change_password)

    def test_profile_password_change_requires_old_password_and_unlocks_account(self):
        self.user.must_change_password = True
        self.user.save(update_fields=['must_change_password'])
        response = self.client.post(reverse('login'), {
            'username': self.user.username, 'password': 'TemporaryPass2026!',
        })
        self.assertRedirects(response, reverse('employee-home'))
        self.assertContains(self.client.get(reverse('employee-home')), 'data-auto-open="true"')
        self.assertRedirects(self.client.get(reverse('clock-in')), reverse('employee-home'))

        response = self.client.post(reverse('employee-password-change'), {
            'old_password': 'WrongPassword2026!',
            'new_password1': 'StrongerNewPass2026!',
            'new_password2': 'StrongerNewPass2026!',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-auto-open="true"')
        self.assertTrue(User.objects.get(pk=self.user.pk).must_change_password)

        response = self.client.post(reverse('employee-password-change'), {
            'old_password': 'TemporaryPass2026!',
            'new_password1': 'StrongerNewPass2026!',
            'new_password2': 'StrongerNewPass2026!',
        })
        self.assertRedirects(response, reverse('employee-home'))
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertTrue(self.user.check_password('StrongerNewPass2026!'))
        self.assertContains(self.client.get(reverse('employee-home')), 'data-auto-open="false"')

    def test_telegram_actions_wait_for_password_change(self):
        from .telegram_views import _destination, _handle_clock_location, _quick_actions

        self.user.must_change_password = True
        self.user.save(update_fields=['must_change_password'])
        self.assertEqual(_quick_actions(self.user), [('Open', '')])
        self.assertEqual(_destination(self.user, 'clock-in'), reverse('employee-home'))
        with patch('core.telegram_views.bot_api') as send_api:
            _handle_clock_location(12345, self.user, {'latitude': 0, 'longitude': 0})
        self.assertIn('change your temporary password', send_api.call_args.args[1]['text'])

    def test_existing_employee_can_change_password_from_profile(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('employee-home')), 'data-password-dialog-open')
        response = self.client.post(reverse('employee-password-change'), {
            'old_password': 'TemporaryPass2026!',
            'new_password1': 'AnotherStrongPass2026!',
            'new_password2': 'AnotherStrongPass2026!',
        })
        self.assertRedirects(response, reverse('employee-home'))
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertTrue(self.user.check_password('AnotherStrongPass2026!'))


class DualRoleEmployeeTests(TestCase):
    def test_superuser_can_link_an_employee_profile_without_losing_admin_access(self):
        branch = Branch.objects.create(name='Boss Branch')
        Position.objects.get_or_create(name='Manager')
        boss = User.objects.create_superuser(username='restaurant-boss', password='BossPassword2026!')
        boss.last_login = timezone.now()
        boss.save(update_fields=['last_login'])
        user_admin = admin.site._registry[User]
        self.assertIn('Create employee profile', str(user_admin.employee_profile_link(boss)))

        request = RequestFactory().get(reverse('admin:core_employee_add'))
        request.user = boss
        account_field = admin.site._registry[Employee].formfield_for_foreignkey(
            Employee._meta.get_field('account'), request,
        )
        self.assertIn(boss, account_field.queryset)

        employee = Employee(account=boss, branch=branch, name='Restaurant Boss', position='Manager')
        admin.site._registry[Employee].save_model(request, employee, None, False)
        boss.refresh_from_db()
        self.assertTrue(boss.is_superuser)
        self.assertTrue(boss.is_staff)
        self.assertFalse(boss.must_change_password)
        self.assertIn('Edit employee profile', str(user_admin.employee_profile_link(boss)))

        form = EmployeeForm(data={
            'name': 'Restaurant Boss', 'branch': str(branch.pk), 'position': 'Manager',
            'username': 'changed-username', 'email': 'changed@example.com',
            'password': 'ChangedPassword2026!', 'is_active': 'on',
        }, instance=employee, branches=[branch])
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        boss.refresh_from_db()
        self.assertEqual(boss.username, 'restaurant-boss')
        self.assertTrue(boss.check_password('BossPassword2026!'))
        self.assertTrue(boss.is_superuser)
        self.assertTrue(boss.is_staff)

        next_branch = Branch.objects.create(name='Boss Next Branch')
        shift = ShiftSchedule.objects.create(
            employee=employee, branch=branch, date=timezone.localdate() + timedelta(days=1),
            start_time=time(9), end_time=time(18),
        )
        employee.branch = next_branch
        admin.site._registry[Employee].save_model(request, employee, None, True)
        shift.refresh_from_db()
        self.assertEqual(shift.branch, next_branch)

        self.client.force_login(boss)
        session = self.client.session
        session['workspace_branch'] = 'all'
        session.save()
        self.assertContains(self.client.get(reverse('employee-list')), 'Restaurant Boss')
        self.assertContains(self.client.get(reverse('dashboard')), 'My attendance')
        self.assertContains(self.client.get(reverse('employee-home')), 'Restaurant Boss')


@override_settings(TELEGRAM_BOT_TOKEN='test-bot-token', TELEGRAM_WEBHOOK_SECRET='test-secret')
class TelegramMiniAppTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        branch = Branch.objects.get(name='Main Restaurant')
        cls.user = User.objects.create_user(username='telegram-worker', password='StaffPassword2026!')
        Employee.objects.create(account=cls.user, branch=branch, name='Telegram Worker')

    def signed_data(self, telegram_id=12345, auth_date=None, signature=None):
        data = {
            'auth_date': str(auth_date or int(clock_time.time())),
            'user': json.dumps({'id': telegram_id, 'first_name': 'Test'}, separators=(',', ':')),
        }
        if signature is not None:
            data['signature'] = signature
        check = '\n'.join(f'{key}={value}' for key, value in sorted(data.items()))
        secret = hmac.new(b'WebAppData', b'test-bot-token', hashlib.sha256).digest()
        data['hash'] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return urlencode(data)

    def test_browser_entry_uses_regular_sign_in_or_current_workspace(self):
        response = self.client.get(reverse('telegram-mini-app'))
        self.assertContains(response, f'data-fallback-url="{reverse("login")}"')
        self.assertNotContains(response, 'Use regular sign in')
        self.client.force_login(self.user)
        response = self.client.get(reverse('telegram-mini-app'))
        self.assertContains(response, f'data-fallback-url="{reverse("employee-home")}"')

    @override_settings(DEBUG=True, ALLOWED_HOSTS=['example.ngrok-free.dev'])
    def test_ngrok_entry_inlines_local_assets_for_mobile_webview(self):
        response = self.client.get(reverse('telegram-mini-app'), HTTP_HOST='example.ngrok-free.dev')
        self.assertContains(response, '<style>')
        self.assertContains(response, 'telegram-bootstrap')
        self.assertContains(response, 'document.addEventListener')
        self.assertContains(response, '<script type="module">')
        self.assertNotContains(response, 'src="/static/core/telegram_app.js')
        self.assertNotContains(response, 'href="/static/core/theme.css')
        self.assertContains(response, 'data:image/png;base64,')

    @override_settings(TELEGRAM_BOT_TOKEN='')
    def test_missing_bot_token_rejects_telegram_auth(self):
        response = self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(TelegramIdentity.objects.exists())

    def test_first_open_requires_existing_account_then_auto_signs_in(self):
        response = self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.assertEqual(response.json()['redirect'], reverse('telegram-link'))
        identity = TelegramIdentity.objects.get(telegram_id=12345)
        self.assertIsNone(identity.user_id)
        response = self.client.post(reverse('telegram-link'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        self.assertRedirects(response, reverse('employee-home'))
        identity.refresh_from_db()
        self.assertEqual(identity.user, self.user)
        self.assertEqual(identity.last_signed_in_user, self.user)
        self.assertIsNotNone(identity.last_signed_in_at)
        self.assertEqual(self.client.session['telegram_verified_id'], 12345)
        self.assertContains(self.client.get(reverse('employee-home')), 'Switch account')
        self.client.post(reverse('logout'))
        response = self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.assertEqual(response.json()['redirect'], reverse('employee-home'))
        self.assertEqual(TelegramIdentity.objects.filter(telegram_id=12345).count(), 1)
        self.assertEqual(self.client.get(reverse('employee-home')).status_code, 200)

    def test_signed_init_data_including_telegram_signature(self):
        data = self.signed_data(signature='telegram-ed25519-signature')
        response = self.client.post(reverse('telegram-auth'), {'init_data': data})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['redirect'], reverse('telegram-link'))
        tampered = data.replace('telegram-ed25519-signature', 'altered-signature')
        response = self.client.post(reverse('telegram-auth'), {'init_data': tampered})
        self.assertEqual(response.status_code, 403)

    def test_regular_web_login_does_not_claim_a_telegram_identity(self):
        identity = TelegramIdentity.objects.create(telegram_id=12345)
        response = self.client.post(reverse('login'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        self.assertEqual(response.status_code, 302)
        identity.refresh_from_db()
        self.assertIsNone(identity.user_id)
        self.assertIsNone(identity.last_signed_in_user_id)

    def test_switch_account_preserves_last_user_then_links_new_user(self):
        branch = Branch.objects.get(name='Main Restaurant')
        other = User.objects.create_user(username='second-worker', password='SecondWorker2026!')
        Employee.objects.create(account=other, branch=branch, name='Second Worker')
        self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.client.post(reverse('telegram-link'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        identity = TelegramIdentity.objects.get(telegram_id=12345)
        first_sign_in = identity.last_signed_in_at
        response = self.client.post(reverse('telegram-switch'))
        self.assertRedirects(response, reverse('telegram-mini-app'))
        identity.refresh_from_db()
        self.assertIsNone(identity.user_id)
        self.assertEqual(identity.last_signed_in_user, self.user)
        self.assertEqual(identity.last_signed_in_at, first_sign_in)
        response = self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.assertEqual(response.json()['redirect'], reverse('telegram-link'))
        response = self.client.post(reverse('telegram-link'), {
            'username': 'second-worker', 'password': 'SecondWorker2026!',
        })
        self.assertRedirects(response, reverse('employee-home'))
        identity.refresh_from_db()
        self.assertEqual(identity.user, other)
        self.assertEqual(identity.last_signed_in_user, other)

    def test_switch_requires_verified_telegram_session(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('telegram-switch')).status_code, 403)

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api')
    @patch('core.admin.bot_api')
    def test_admin_reassignment_updates_user_admin_and_telegram_session(self, send_api, _send_view_api):
        branch = Branch.objects.get(name='Main Restaurant')
        other = User.objects.create_user(username='admin-reassigned-worker', password='SecondWorker2026!')
        Employee.objects.create(account=other, branch=branch, name='Reassigned Worker')
        self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.client.post(reverse('telegram-link'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        identity = TelegramIdentity.objects.get(telegram_id=12345)
        administrator = User.objects.create_superuser(username='identity-admin', password='StrongAdmin2026!')
        admin_client = Client()
        admin_client.force_login(administrator)
        self.assertContains(admin_client.get(reverse('admin:core_user_change', args=[self.user.pk])), '12345')
        with self.captureOnCommitCallbacks(execute=True):
            response = admin_client.post(reverse('admin:core_telegramidentity_change', args=[identity.pk]), {
                'user': str(other.pk), '_save': 'Save',
            })
        self.assertEqual(response.status_code, 302)
        identity.refresh_from_db()
        self.assertEqual(identity.user, other)
        self.assertEqual(identity.last_signed_in_user, self.user)
        self.assertContains(admin_client.get(reverse('admin:core_user_change', args=[other.pk])), '12345')
        self.assertEqual(send_api.call_args.args[0], 'sendMessage')
        response = self.client.get(reverse('employee-home'))
        self.assertContains(response, 'Reassigned Worker')
        self.assertEqual(self.client.session['_auth_user_id'], str(other.pk))
        identity.refresh_from_db()
        self.assertEqual(identity.last_signed_in_user, other)
        self.assertIsNotNone(identity.last_signed_in_at)

    def test_identity_cannot_link_a_second_telegram_account(self):
        self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.client.post(reverse('telegram-link'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        self.client.post(reverse('logout'))
        self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data(67890)})
        response = self.client.post(reverse('telegram-link'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        self.assertContains(response, 'already linked to another Telegram account')
        self.assertIsNone(TelegramIdentity.objects.get(telegram_id=67890).user_id)

    def test_rejects_tampered_or_expired_init_data(self):
        tampered = self.signed_data().replace('first_name%22%3A%22Test', 'first_name%22%3A%22Other')
        self.assertEqual(self.client.post(reverse('telegram-auth'), {'init_data': tampered}).status_code, 403)
        expired = self.signed_data(auth_date=int(clock_time.time()) - 7200)
        self.assertEqual(self.client.post(reverse('telegram-auth'), {'init_data': expired}).status_code, 403)
        self.assertFalse(TelegramIdentity.objects.exists())

    def test_webhook_requires_its_secret(self):
        response = self.client.post(reverse('telegram-webhook'), data='{}', content_type='application/json')
        self.assertEqual(response.status_code, 403)

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api')
    def test_bot_switch_unlinks_and_invalidates_existing_mini_app_session(self, send_api):
        self.client.post(reverse('telegram-auth'), {'init_data': self.signed_data()})
        self.client.post(reverse('telegram-link'), {
            'username': 'telegram-worker', 'password': 'StaffPassword2026!',
        })
        update = {'message': {'chat': {'id': 12345, 'type': 'private'}, 'from': {'id': 12345}, 'text': '/switch'}}
        response = self.client.post(reverse('telegram-webhook'), data=json.dumps(update), content_type='application/json',
                                    HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret')
        self.assertEqual(response.status_code, 200)
        identity = TelegramIdentity.objects.get(telegram_id=12345)
        self.assertIsNone(identity.user_id)
        self.assertEqual(identity.last_signed_in_user, self.user)
        self.assertEqual(send_api.call_args.args[1]['reply_markup']['keyboard'], [[{'text': 'Open'}]])
        response = self.client.get(reverse('employee-home'))
        self.assertRedirects(response, reverse('telegram-mini-app'), fetch_redirect_response=False)

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api')
    def test_bot_start_creates_pending_contact_and_quick_keyboard(self, send_api):
        update = {'message': {
            'chat': {'id': 12345, 'type': 'private'},
            'from': {'id': 12345, 'first_name': 'Test'},
            'text': '/start',
        }}
        response = self.client.post(
            reverse('telegram-webhook'), data=json.dumps(update), content_type='application/json',
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(TelegramIdentity.objects.get(telegram_id=12345).user_id)
        self.assertEqual(send_api.call_args.args[0], 'sendMessage')
        markup = send_api.call_args.args[1]['reply_markup']
        self.assertEqual(markup['keyboard'], [[{'text': 'Open'}]])
        self.assertTrue(markup['is_persistent'])

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.management.commands.configure_telegram_bot.bot_api')
    def test_configure_bot_uses_open_label_and_refreshes_linked_keyboard(self, send_api):
        TelegramIdentity.objects.create(telegram_id=12345, user=self.user)
        TelegramIdentity.objects.create(telegram_id=67890)
        call_command('configure_telegram_bot', refresh_keyboards=True, verbosity=0)
        calls = [(call.args[0], call.args[1]) for call in send_api.call_args_list]
        menu = next(payload for method, payload in calls if method == 'setChatMenuButton')
        self.assertEqual(menu['menu_button']['text'], 'Open')
        webhook = next(payload for method, payload in calls if method == 'setWebhook')
        self.assertIn('callback_query', webhook['allowed_updates'])
        message = next(payload for method, payload in calls if method == 'sendMessage' and payload['chat_id'] == 12345)
        self.assertEqual(message['reply_markup']['keyboard'][0][0]['text'], 'Open')
        self.assertIn({'text': 'Clock in'}, message['reply_markup']['keyboard'][0])
        pending = next(payload for method, payload in calls if method == 'sendMessage' and payload['chat_id'] == 67890)
        self.assertEqual(pending['reply_markup']['keyboard'], [[{'text': 'Open'}]])
        self.assertIn('sign in', pending['text'])

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api_file')
    @patch('core.telegram_views.bot_api')
    def test_quick_actions_follow_user_permissions(self, send_api, send_file):
        TelegramIdentity.objects.create(telegram_id=12345, user=self.user)
        branch = self.user.employee_profile.branch
        branch.latitude, branch.longitude = 41.311081, 69.240562
        branch.save(update_fields=['latitude', 'longitude'])
        update = {'message': {
            'chat': {'id': 12345, 'type': 'private'},
            'from': {'id': 12345},
            'text': '/menu',
        }}
        def send_update():
            return self.client.post(
                reverse('telegram-webhook'), data=json.dumps(update), content_type='application/json',
                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret',
            )

        self.assertEqual(send_update().status_code, 200)
        self.assertEqual(send_api.call_args.args[1]['reply_markup']['keyboard'], [
            [{'text': 'Open'}, {'text': 'Clock in'}],
            [{'text': 'Clock out'}, {'text': 'My hours'}],
        ])
        update['message']['text'] = 'Clock in'
        self.assertEqual(send_update().status_code, 200)
        self.assertTrue(send_api.call_args.args[1]['reply_markup']['keyboard'][0][0]['request_location'])
        update['message']['text'] = 'My hours'
        self.assertEqual(send_update().status_code, 200)
        self.assertEqual(send_file.call_args.args[0], 'sendPhoto')
        self.assertTrue(send_file.call_args.args[3].startswith(b'\x89PNG'))
        self.assertIn('Completed hours:', send_file.call_args.args[1]['caption'])
        update['message']['text'] = 'Time control'
        self.assertEqual(send_update().status_code, 200)
        self.assertNotIn('inline_keyboard', send_api.call_args.args[1]['reply_markup'])

        admin = User.objects.create_superuser(username='telegram-admin', password='StrongAdmin2026!')
        TelegramIdentity.objects.filter(telegram_id=12345).update(user=admin)
        update['message']['text'] = '/menu'
        self.assertEqual(send_update().status_code, 200)
        labels = [button['text'] for row in send_api.call_args.args[1]['reply_markup']['keyboard'] for button in row]
        self.assertEqual(labels, ['Open', "Today's summary", 'Export', 'Team report'])
        update['message']['text'] = "Today's summary"
        self.assertEqual(send_update().status_code, 200)
        self.assertIn('Working now:', send_api.call_args.args[1]['text'])
        update['message']['text'] = 'Export'
        self.assertEqual(send_update().status_code, 200)
        self.assertEqual(
            send_api.call_args.args[1]['reply_markup']['inline_keyboard'][0][0]['callback_data'],
            'exp:week',
        )

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api')
    def test_bot_clock_uses_fresh_location_and_one_daily_record(self, send_api):
        branch = self.user.employee_profile.branch
        branch.latitude, branch.longitude, branch.allowed_radius_m = 41.311081, 69.240562, 100
        branch.save(update_fields=['latitude', 'longitude', 'allowed_radius_m'])
        TelegramIdentity.objects.create(telegram_id=12345, user=self.user)

        def send_message(text=None, location=None):
            message = {'chat': {'id': 12345, 'type': 'private'}, 'from': {'id': 12345}}
            if text is not None:
                message['text'] = text
            if location is not None:
                message['location'] = location
            return self.client.post(reverse('telegram-webhook'), data=json.dumps({'message': message}),
                                    content_type='application/json', HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret')

        near = {'latitude': 41.311081, 'longitude': 69.240562, 'horizontal_accuracy': 5}
        far = {'latitude': 41.4, 'longitude': 69.3, 'horizontal_accuracy': 5}
        self.assertEqual(send_message(location=near).status_code, 200)
        self.assertFalse(AttendanceRecord.objects.exists())
        self.assertEqual(send_message(text='Clock in').status_code, 200)
        self.assertTrue(send_api.call_args.args[1]['reply_markup']['keyboard'][0][0]['request_location'])
        # The location can arrive in a different Passenger worker, where the
        # process-local Django cache has no memory of the earlier button press.
        from django.core.cache import cache
        cache.clear()
        self.assertEqual(send_message(location=far).status_code, 200)
        self.assertIn('outside', send_api.call_args.args[1]['text'])
        self.assertEqual(send_api.call_args.args[1]['reply_markup']['keyboard'][1][0]['text'], 'Back to menu')
        self.assertFalse(AttendanceRecord.objects.exists())
        self.assertEqual(send_message(text='Back to menu').status_code, 200)
        self.assertIn('cancelled', send_api.call_args.args[1]['text'])
        menu_labels = [button['text'] for row in send_api.call_args.args[1]['reply_markup']['keyboard'] for button in row]
        self.assertEqual(menu_labels, ['Open', 'Clock in', 'Clock out', 'My hours'])
        self.assertEqual(TelegramIdentity.objects.get(telegram_id=12345).pending_clock_action, '')
        self.assertEqual(send_message(location=near).status_code, 200)
        self.assertIn('Tap Clock in or Clock out first', send_api.call_args.args[1]['text'])
        self.assertFalse(AttendanceRecord.objects.exists())
        self.assertEqual(send_message(text='Clock in').status_code, 200)
        self.assertEqual(send_message(location=near).status_code, 200)
        self.assertEqual(TelegramIdentity.objects.get(telegram_id=12345).pending_clock_action, '')
        record = AttendanceRecord.objects.get()
        first_start = record.clock_in
        self.assertIn('Clocked in at', send_api.call_args.args[1]['text'])
        self.assertEqual(send_message(text='Clock out').status_code, 200)
        self.assertEqual(send_message(location=near).status_code, 200)
        record.refresh_from_db()
        self.assertIsNotNone(record.clock_out)
        self.assertIn('worked', send_api.call_args.args[1]['text'])
        self.assertEqual(send_message(text='Clock in').status_code, 200)
        self.assertEqual(send_message(location=near).status_code, 200)
        record.refresh_from_db()
        self.assertIsNone(record.clock_out)
        self.assertEqual(record.clock_in, first_start)
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api')
    def test_bot_clock_location_request_expires(self, send_api):
        branch = self.user.employee_profile.branch
        branch.latitude, branch.longitude = 41.311081, 69.240562
        branch.save(update_fields=['latitude', 'longitude'])
        identity = TelegramIdentity.objects.create(telegram_id=12345, user=self.user)
        from .telegram_views import _handle_clock_location, _request_clock_location
        _request_clock_location(12345, 'clock-in', self.user)
        TelegramIdentity.objects.filter(pk=identity.pk).update(
            pending_clock_requested_at=timezone.now() - timedelta(minutes=4),
        )
        _handle_clock_location(12345, self.user, {'latitude': 41.311081, 'longitude': 69.240562})
        self.assertIn('expired', send_api.call_args.args[1]['text'])
        self.assertFalse(AttendanceRecord.objects.exists())

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api')
    def test_today_summary_stays_within_allowed_branches(self, send_api):
        main_branch = Branch.objects.get(name='Main Restaurant')
        other_branch = Branch.objects.create(name='Other Restaurant')
        other_user = User.objects.create_user(username='other-telegram-worker', password='StaffPassword2026!')
        other_employee = Employee.objects.create(account=other_user, branch=other_branch, name='Other Branch Worker')
        AttendanceRecord.objects.create(employee=self.user.employee_profile, branch=main_branch, clock_in=timezone.now())
        AttendanceRecord.objects.create(employee=other_employee, branch=other_branch, clock_in=timezone.now())
        manager = User.objects.create_user(username='branch-manager', password='StrongAdmin2026!')
        manager.user_permissions.add(Permission.objects.get(codename='workspace_attendance_view'))
        manager.allowed_branches.add(main_branch)
        TelegramIdentity.objects.create(telegram_id=12345, user=manager)
        update = {'message': {'chat': {'id': 12345, 'type': 'private'}, 'from': {'id': 12345}, 'text': "Today's summary"}}
        response = self.client.post(
            reverse('telegram-webhook'), data=json.dumps(update), content_type='application/json',
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret',
        )
        self.assertEqual(response.status_code, 200)
        text = send_api.call_args.args[1]['text']
        self.assertIn('Telegram Worker', text)
        self.assertNotIn('Other Branch Worker', text)

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api_file')
    @patch('core.telegram_views.bot_api')
    def test_export_callbacks_recheck_access_and_scope_files(self, send_api, send_file):
        main_branch = Branch.objects.get(name='Main Restaurant')
        other_branch = Branch.objects.create(name='Other Restaurant')
        other_user = User.objects.create_user(username='outside-export', password='StaffPassword2026!')
        other_employee = Employee.objects.create(account=other_user, branch=other_branch, name='Outside Worker')
        start = timezone.now() - timedelta(hours=2)
        AttendanceRecord.objects.create(employee=self.user.employee_profile, branch=main_branch, clock_in=start, clock_out=timezone.now())
        AttendanceRecord.objects.create(employee=other_employee, branch=other_branch, clock_in=start, clock_out=timezone.now())
        last_month_day = (timezone.localdate().replace(day=1) - timedelta(days=1)).replace(day=1)
        old_start = timezone.make_aware(datetime.combine(last_month_day, time(9)))
        AttendanceRecord.objects.create(employee=self.user.employee_profile, branch=main_branch,
                                        clock_in=old_start, clock_out=old_start + timedelta(hours=3))
        recent_day = timezone.localdate() - timedelta(days=14)
        recent_start = timezone.make_aware(datetime.combine(recent_day, time(9)))
        AttendanceRecord.objects.create(employee=self.user.employee_profile, branch=main_branch,
                                        clock_in=recent_start, clock_out=recent_start + timedelta(hours=3))
        manager = User.objects.create_user(username='export-manager', password='StrongAdmin2026!')
        manager.user_permissions.add(Permission.objects.get(codename='workspace_export'))
        manager.allowed_branches.add(main_branch)
        TelegramIdentity.objects.create(telegram_id=12345, user=manager)

        def callback(data):
            return self.client.post(reverse('telegram-webhook'), data=json.dumps({
                'callback_query': {'id': 'callback-1', 'from': {'id': 12345},
                                   'message': {'chat': {'id': 12345, 'type': 'private'}}, 'data': data},
            }), content_type='application/json', HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret')

        self.assertEqual(callback('exp:week').status_code, 200)
        messages = [call.args[1] for call in send_api.call_args_list if call.args[0] == 'sendMessage']
        self.assertEqual(messages[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data'], 'exp:week:csv')
        self.assertEqual(callback('exp:week:csv').status_code, 200)
        self.assertEqual(send_file.call_args.args[0], 'sendDocument')
        self.assertIn(b'Telegram Worker', send_file.call_args.args[3])
        self.assertNotIn(b'Outside Worker', send_file.call_args.args[3])
        self.assertNotIn(last_month_day.isoformat().encode(), send_file.call_args.args[3])
        self.assertEqual(callback('exp:week:xlsx').status_code, 200)
        self.assertTrue(send_file.call_args.args[3].startswith(b'PK'))
        self.assertEqual(callback('exp:month:csv').status_code, 200)
        self.assertIn(recent_day.isoformat().encode(), send_file.call_args.args[3])
        self.assertEqual(callback('exp:previous-month:csv').status_code, 200)
        self.assertIn(last_month_day.isoformat().encode(), send_file.call_args.args[3])
        self.assertEqual(callback('exp:all:csv').status_code, 200)
        self.assertIn(last_month_day.isoformat().encode(), send_file.call_args.args[3])
        self.assertNotIn(b'Outside Worker', send_file.call_args.args[3])

        manager.user_permissions.clear()
        manager = User.objects.get(pk=manager.pk)
        send_file.reset_mock()
        self.assertEqual(callback('exp:week:csv').status_code, 200)
        send_file.assert_not_called()
        self.assertTrue(send_api.call_args.args[1]['show_alert'])

    @override_settings(TELEGRAM_MINI_APP_URL='https://example.com/telegram/')
    @patch('core.telegram_views.bot_api_file')
    @patch('core.telegram_views.bot_api')
    def test_team_report_image_shows_only_permitted_branch(self, send_api, send_file):
        main_branch = Branch.objects.get(name='Main Restaurant')
        other_branch = Branch.objects.create(name='Other Restaurant')
        other_user = User.objects.create_user(username='outside-report', password='StaffPassword2026!')
        other_employee = Employee.objects.create(account=other_user, branch=other_branch, name='Outside Worker')
        start = timezone.now() - timedelta(hours=2)
        AttendanceRecord.objects.create(employee=self.user.employee_profile, branch=main_branch, clock_in=start, clock_out=timezone.now())
        AttendanceRecord.objects.create(employee=other_employee, branch=other_branch, clock_in=start, clock_out=timezone.now())
        manager = User.objects.create_user(username='report-manager', password='StrongAdmin2026!')
        manager.user_permissions.add(Permission.objects.get(codename='workspace_dashboard'))
        manager.allowed_branches.add(main_branch)
        TelegramIdentity.objects.create(telegram_id=12345, user=manager)

        data = team_report_data(manager.allowed_branches.all())
        self.assertEqual(data['completed_shifts'], 1)
        self.assertEqual(data['last_seven_workers'], 1)
        self.assertEqual(data['top_employees'][0][0], 'Telegram Worker')
        self.assertNotIn('Outside Worker', [name for name, _ in data['top_employees']])
        image = Image.open(BytesIO(team_report_png(data)))
        self.assertEqual(image.format, 'PNG')
        update = {'message': {'chat': {'id': 12345, 'type': 'private'}, 'from': {'id': 12345}, 'text': 'Team report'}}
        response = self.client.post(reverse('telegram-webhook'), data=json.dumps(update), content_type='application/json',
                                    HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-secret')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(send_file.call_args.args[0], 'sendPhoto')
        self.assertEqual(send_file.call_args.kwargs['file_field'], 'photo')


class AttendanceFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.branch = Branch.objects.get(name='Main Restaurant')
        cls.branch.latitude = 41.311081
        cls.branch.longitude = 69.240562
        cls.branch.allowed_radius_m = 100
        cls.branch.save(update_fields=['latitude', 'longitude', 'allowed_radius_m'])
        cls.location = {'latitude': '41.311081', 'longitude': '69.240562', 'accuracy': '5'}
        cls.other_branch = Branch.objects.create(name='Branch 2')
        cls.admin = User.objects.create_superuser(username='manager', password='StrongAdmin2026!')
        cls.user = User.objects.create_user(username='worker', password='StrongStaff2026!')
        cls.employee = Employee.objects.create(
            account=cls.user, name='Test Worker', position='Service', branch=cls.branch,
        )
        cls.other_user = User.objects.create_user(username='other', password='StrongStaff2026!')
        cls.other_employee = Employee.objects.create(
            account=cls.other_user, name='Other Worker', branch=cls.branch,
        )

    def test_username_password_login_routes_by_role_without_otp(self):
        self.assertContains(self.client.get(reverse('login')), 'core/password_toggle.js')
        self.assertContains(self.client.get(reverse('admin:login')), 'core/password_toggle.js')
        response = self.client.post(reverse('login'), {'username': 'worker', 'password': 'StrongStaff2026!'})
        self.assertRedirects(response, reverse('employee-home'))
        self.assertRedirects(self.client.get(reverse('employee-profile')), reverse('employee-home'))
        self.assertContains(self.client.get(reverse('employee-home')), 'Test Worker')
        self.client.post(reverse('logout'))
        response = self.client.post(reverse('admin-login'), {'username': 'manager', 'password': 'StrongAdmin2026!'})
        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        self.assertContains(self.client.get(reverse('admin:index')), 'core/jazzmin.css')
        self.assertContains(self.client.get(reverse('admin:index')), 'core/password_toggle.js')
        self.assertNotIn('mfa', response.url)

    def test_staff_flag_alone_does_not_grant_full_admin_access(self):
        limited = User.objects.create_user(
            username='limited_manager', password='StrongStaff2026!', is_staff=True,
        )
        self.client.force_login(limited)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)
        self.assertEqual(self.client.get(reverse('export-download')).status_code, 403)

    def test_sidebar_order_and_removed_device_page(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('dashboard'))
        sidebar = response.content.decode().split('aria-label="Admin workspace"', 1)[1].split('</nav>', 1)[0]
        labels = ['Overview', 'Time control', 'Attendance', 'Employees', 'Branches', 'Export']
        positions = [sidebar.index(label) for label in labels]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn('Device access', sidebar)
        self.assertContains(response, 'Django Admin')
        self.assertContains(response, 'Sign out')
        self.assertEqual(self.client.get('/admin/device-access/').status_code, 404)
        self.assertFalse(Permission.objects.filter(codename='workspace_device').exists())

    def test_employee_clock_actions_are_private_and_server_timed(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)
        before = timezone.now()
        self.assertRedirects(self.client.post(reverse('clock-in'), self.location), reverse('employee-home'))
        record = AttendanceRecord.objects.get(employee=self.employee)
        self.assertGreaterEqual(record.clock_in, before)
        self.client.post(reverse('clock-in'), self.location)
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.employee).count(), 1)
        self.client.post(reverse('clock-out'), self.location)
        record.refresh_from_db()
        self.assertIsNotNone(record.clock_out)
        self.assertGreater(record.clock_out, record.clock_in)
        self.client.post(reverse('clock-out'), self.location)
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.employee).count(), 1)

    @patch('core.views.bot_api')
    def test_web_clock_sends_telegram_confirmation_only_for_linked_success(self, send_api):
        TelegramIdentity.objects.create(telegram_id=12345, user=self.user)
        self.client.force_login(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('clock-in'), self.location)
        self.assertEqual(send_api.call_count, 1)
        self.assertEqual(send_api.call_args.args[0], 'sendMessage')
        self.assertEqual(send_api.call_args.args[1]['chat_id'], 12345)
        self.assertIn('Clocked in at', send_api.call_args.args[1]['text'])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('clock-in'), self.location)
        self.assertEqual(send_api.call_count, 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('clock-out'), self.location)
        self.assertEqual(send_api.call_count, 2)
        self.assertIn('worked', send_api.call_args.args[1]['text'])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('clock-out'), self.location)
        self.assertEqual(send_api.call_count, 2)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('clock-in'), {'latitude': '41.4', 'longitude': '69.3', 'accuracy': '5'})
        self.assertEqual(send_api.call_count, 2)

    def test_admin_creates_employee_login_and_deactivation_blocks_it(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('employee-new'), {
            'name': 'New Worker', 'position': 'Chef',
            'username': 'newworker', 'password': 'StrongNew2026!', 'is_active': 'on', 'branch': str(self.branch.pk),
        })
        created = Employee.objects.get(account__username='newworker')
        self.assertRedirects(response, reverse('admin-employee-profile', args=[created.pk]))
        self.assertTrue(created.account.check_password('StrongNew2026!'))
        self.assertNotEqual(created.account.password, 'StrongNew2026!')
        self.client.post(reverse('employee-edit', args=[created.pk]), {
            'name': 'New Worker', 'position': 'Chef',
            'username': 'newworker', 'password': '', 'branch': str(self.branch.pk),
        })
        created.refresh_from_db()
        created.account.refresh_from_db()
        self.assertFalse(created.is_active)
        self.assertFalse(created.account.is_active)
        self.client.post(reverse('logout'))
        response = self.client.post(reverse('login'), {'username': 'newworker', 'password': 'StrongNew2026!'})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_new_employee_password_only_requires_eight_characters(self):
        self.client.force_login(self.admin)
        payload = {
            'name': 'Simple Password Worker', 'branch': str(self.branch.pk),
            'position': 'Waiter', 'username': 'simplepasswordworker',
            'is_active': 'on',
        }
        too_short = self.client.post(reverse('employee-new'), {**payload, 'password': '1234567'})
        self.assertContains(too_short, 'Use at least 8 characters.')
        self.assertFalse(Employee.objects.filter(account__username='simplepasswordworker').exists())

        created_response = self.client.post(reverse('employee-new'), {**payload, 'password': 'password'})
        employee = Employee.objects.get(account__username='simplepasswordworker')
        self.assertRedirects(created_response, reverse('admin-employee-profile', args=[employee.pk]))
        self.assertTrue(employee.account.check_password('password'))

        edit = self.client.post(reverse('employee-edit', args=[employee.pk]), {
            **payload, 'password': 'password',
        })
        self.assertContains(edit, 'too common')

    def test_new_position_is_reused(self):
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse('employee-new')), 'Employee ID')
        response = self.client.post(reverse('employee-new'), {
            'name': 'Event Worker', 'branch': str(self.branch.pk),
            'position': '__new__', 'new_position': 'Event Coordinator',
            'username': 'eventworker', 'password': 'StrongEvent2026!', 'is_active': 'on',
        })
        created = Employee.objects.get(account__username='eventworker')
        self.assertRedirects(response, reverse('admin-employee-profile', args=[created.pk]))
        self.assertEqual(created.position, 'Event Coordinator')
        self.assertTrue(Position.objects.filter(name='Event Coordinator').exists())
        self.assertContains(self.client.get(reverse('employee-new')), 'Event Coordinator')
        self.assertNotContains(self.client.get(reverse('employee-edit', args=[created.pk])), 'Employee ID')
        response = self.client.post(reverse('employee-edit', args=[created.pk]), {
            'name': 'Event Worker', 'branch': str(self.branch.pk),
            'position': 'Manager', 'username': 'eventworker',
            'password': '', 'is_active': 'on',
        })
        self.assertRedirects(response, reverse('employee-list'))
        created.refresh_from_db()
        self.assertEqual(created.position, 'Manager')
        position = Position.objects.get(name='Manager')
        position.name = 'Team Manager'
        admin.site._registry[Position].save_model(None, position, None, True)
        created.refresh_from_db()
        self.assertEqual(created.position, 'Team Manager')

    def test_position_dropdown_has_five_defaults_and_preserves_legacy_edit(self):
        self.client.force_login(self.admin)
        form = self.client.get(reverse('employee-new')).context['form']
        choices = [value for value, _ in form.fields['position'].choices]
        self.assertEqual(choices, ['', 'Manager', 'Cashier', 'Chef', 'Cleaner', 'Waiter', '__new__'])
        self.assertEqual(Position.objects.count(), 5)
        edit = self.client.get(reverse('employee-edit', args=[self.employee.pk])).context['form']
        self.assertIn('Service', [value for value, _ in edit.fields['position'].choices])

    def test_correction_is_audited_and_csv_uses_local_overnight_date(self):
        zone = timezone.get_current_timezone()
        day = timezone.localdate() - timedelta(days=1)
        start = timezone.make_aware(datetime.combine(day, time(22, 15)), zone)
        end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time(6, 5)), zone)
        record = AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=start)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('attendance-correction', args=[record.pk]), {
            'clock_in': start.strftime('%Y-%m-%dT%H:%M'),
            'clock_out': end.strftime('%Y-%m-%dT%H:%M'),
            'info': 'Forgot to clock out after closing.',
        })
        self.assertRedirects(response, reverse('attendance-list'))
        record.refresh_from_db()
        self.assertEqual(record.clock_out, end)
        log = AttendanceAuditLog.objects.get(attendance=record)
        self.assertIsNone(log.old_values['clock_out'])
        self.assertEqual(log.admin, self.admin)
        self.assertEqual(log.info, 'Forgot to clock out after closing.')
        response = self.client.get(reverse('export-download'), {
            'employee': str(self.employee.pk), 'start_date': day.isoformat(), 'end_date': day.isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn(day.isoformat().encode(), response.content)
        self.assertIn(b'Test Worker,worker', response.content)
        self.assertNotIn(b'EMP-2', response.content)

    def test_schedule_is_visible_to_employee_and_editable_by_admin(self):
        self.client.force_login(self.admin)
        day = timezone.localdate() + timedelta(days=1)
        response = self.client.post(reverse('schedule-new', args=[self.employee.pk]), {
            'date': day.isoformat(), 'start_time': '09:00', 'end_time': '17:00',
        })
        self.assertRedirects(response, reverse('admin-employee-profile', args=[self.employee.pk]))
        shift = ShiftSchedule.objects.get(employee=self.employee, date=day)
        self.client.post(reverse('logout'))
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('employee-home')), '09:00–17:00')
        self.assertEqual(self.client.post(reverse('schedule-delete', args=[self.employee.pk, shift.pk])).status_code, 403)

    def test_missed_planned_shift_appears_in_personal_history(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        ShiftSchedule.objects.create(
            employee=self.employee, branch=self.branch, date=yesterday,
            start_time=time(9), end_time=time(17),
        )
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('employee-home')), 'Missed shift')

    def test_unchanged_correction_does_not_create_audit_entry(self):
        start = timezone.localtime(timezone.now()).replace(second=0, microsecond=0)
        end = start + timedelta(hours=8)
        record = AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=start, clock_out=end)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('attendance-correction', args=[record.pk]), {
            'clock_in': start.strftime('%Y-%m-%dT%H:%M'),
            'clock_out': end.strftime('%Y-%m-%dT%H:%M'),
            'info': 'No change',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AttendanceAuditLog.objects.filter(attendance=record).exists())

    def test_post_actions_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('clock-in')).status_code, 403)
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.employee).exists())

    def test_branch_switch_filters_workspace_and_direct_record_access(self):
        self.client.force_login(self.admin)
        second_user = User.objects.create_user(username='second', password='StrongStaff2026!')
        second = Employee.objects.create(account=second_user, name='Branch Two Worker', branch=self.other_branch)
        record = AttendanceRecord.objects.create(employee=second, branch=self.other_branch, clock_in=timezone.now())
        self.assertNotContains(self.client.get(reverse('employee-list')), 'Branch Two Worker')
        self.assertEqual(self.client.get(reverse('attendance-correction', args=[record.pk])).status_code, 404)
        response = self.client.post(reverse('select-workspace'), {
            'branch': str(self.other_branch.pk), 'next': reverse('employee-list'),
        })
        self.assertRedirects(response, reverse('employee-list'))
        self.assertContains(self.client.get(reverse('employee-list')), 'Branch Two Worker')
        self.assertNotContains(self.client.get(reverse('employee-list')), 'Test Worker')
        self.assertEqual(self.client.get(reverse('employee-edit', args=[self.employee.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('attendance-correction', args=[record.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('select-workspace'), {'branch': 'not-a-uuid'}).status_code, 404)
        csv = self.client.get(reverse('export-download'))
        content = csv.content
        self.assertIn(b'Branch Two Worker,second', content)
        self.assertNotIn(b'EMP-1', content)

    def test_admin_time_control_start_stop_and_audit(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('time-control')), 'Test Worker')

        response = self.client.post(reverse('time-action', args=[self.employee.pk, 'start']))
        self.assertRedirects(response, reverse('time-control'))
        record = AttendanceRecord.objects.get(employee=self.employee)
        self.assertEqual(record.branch, self.branch)
        self.assertIsNone(record.clock_out)
        self.assertEqual(AttendanceAuditLog.objects.filter(attendance=record).count(), 1)
        self.assertContains(self.client.get(reverse('time-control')), 'data-live-start=')
        self.client.post(reverse('time-action', args=[self.employee.pk, 'start']))
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.employee).count(), 1)
        self.employee.is_active = False
        self.employee.save(update_fields=['is_active'])
        self.client.post(reverse('time-action', args=[self.employee.pk, 'stop']))
        record.refresh_from_db()
        self.assertGreater(record.clock_out, record.clock_in)
        self.assertEqual(AttendanceAuditLog.objects.filter(attendance=record).count(), 2)
        page = self.client.get(reverse('time-control'))
        self.assertContains(page, 'Test Worker')
        row = next(row for row in page.context['rows'] if row['employee'] == self.employee)
        self.assertEqual(row['current_record'], record)
        self.assertEqual(row['work_hours'], round(worked_hours(record), 1))
        self.assertContains(page, record.clock_in.astimezone(timezone.get_current_timezone()).strftime('%H:%M'))

    def test_time_control_action_returns_to_current_page_safely(self):
        self.client.force_login(self.admin)
        action = reverse('time-action', args=[self.employee.pk, 'start'])
        current_page = reverse('time-control') + '?page=2&page_size=50'
        response = self.client.post(action, {'next': current_page})
        self.assertEqual(response['Location'], current_page)
        response = self.client.post(
            reverse('time-action', args=[self.employee.pk, 'stop']),
            {'next': 'https://example.com/steal'},
        )
        self.assertEqual(response['Location'], reverse('time-control'))

    def test_historical_overnight_entry_and_overlap_rejected(self):
        self.client.force_login(self.admin)
        day = timezone.localdate() - timedelta(days=2)
        payload = {
            'employee': str(self.employee.pk), 'date': day.isoformat(),
            'start_time': '22:00', 'end_time': '06:00', 'info': 'Manager entered forgotten shift.',
        }
        self.assertRedirects(self.client.post(reverse('time-entry-new'), payload), reverse('time-control'))
        record = AttendanceRecord.objects.get(employee=self.employee)
        self.assertEqual(timezone.localtime(record.clock_out).date(), day + timedelta(days=1))
        self.assertEqual(AttendanceAuditLog.objects.get(attendance=record).info, payload['info'])
        payload.update(start_time='23:00', end_time='05:00')
        response = self.client.post(reverse('time-entry-new'), payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'overlap')
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.employee).count(), 1)

    def test_moving_employee_keeps_past_branch_and_moves_future_schedule(self):
        self.client.force_login(self.admin)
        yesterday = timezone.localdate() - timedelta(days=1)
        tomorrow = timezone.localdate() + timedelta(days=1)
        start = timezone.make_aware(datetime.combine(yesterday, time(9)))
        record = AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=start, clock_out=start + timedelta(hours=8))
        shift = ShiftSchedule.objects.create(employee=self.employee, branch=self.branch, date=tomorrow, start_time=time(9), end_time=time(17))
        response = self.client.post(reverse('employee-edit', args=[self.employee.pk]), {
            'name': self.employee.name,
            'position': self.employee.position, 'branch': str(self.other_branch.pk),
            'username': self.user.username, 'password': '', 'is_active': 'on',
        })
        self.assertRedirects(response, reverse('employee-list'))
        self.employee.refresh_from_db()
        record.refresh_from_db()
        shift.refresh_from_db()
        self.assertEqual(self.employee.branch, self.other_branch)
        self.assertEqual(record.branch, self.branch)
        self.assertEqual(shift.branch, self.other_branch)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_restarting_same_day_reuses_one_record_for_admin_and_employee(self):
        self.client.force_login(self.admin)
        start = reverse('time-action', args=[self.employee.pk, 'start'])
        stop = reverse('time-action', args=[self.employee.pk, 'stop'])
        self.client.post(start)
        record = AttendanceRecord.objects.get(employee=self.employee)
        first_start = record.clock_in
        self.client.post(stop)
        self.client.post(start)
        self.client.post(stop)
        self.client.force_login(self.user)
        self.client.post(reverse('clock-in'), self.location)
        self.client.post(reverse('clock-out'), self.location)
        record.refresh_from_db()
        self.assertEqual(AttendanceRecord.objects.filter(employee=self.employee).count(), 1)
        self.assertEqual(record.clock_in, first_start)
        self.assertEqual(record.work_date, timezone.localdate())
        self.assertIsNotNone(record.clock_out)
        self.assertEqual(AttendanceAuditLog.objects.filter(attendance=record).count(), 4)

    def test_one_record_per_day_is_enforced_and_manual_duplicate_is_rejected(self):
        today = timezone.localdate() - timedelta(days=1)
        start = timezone.make_aware(datetime.combine(today, time(9)))
        AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=start, clock_out=start + timedelta(hours=1))
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=start)
        self.client.force_login(self.admin)
        response = self.client.post(reverse('time-entry-new'), {
            'employee': str(self.employee.pk), 'date': today.isoformat(),
            'start_time': '00:01', 'end_time': '00:02', 'info': 'Duplicate test',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already has a record for that date')

    def test_page_roles_limit_navigation_and_actions(self):
        call_command('setup_roles', verbosity=0)
        viewer = Group.objects.get(name='Attendance Viewer')
        self.user.groups.add(viewer)
        self.user.allowed_branches.add(self.branch)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        page = self.client.get(reverse('time-control'))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'Start work')
        self.assertEqual(self.client.post(reverse('time-action', args=[self.employee.pk, 'start'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('export-page')).status_code, 200)
        self.assertEqual(self.client.get(reverse('branch-list')).status_code, 403)
        self.assertContains(self.client.get(reverse('dashboard')), 'Export')
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 302)

    def test_time_supervisor_can_act_without_employee_management(self):
        call_command('setup_roles', verbosity=0)
        supervisor = User.objects.create_user(username='supervisor', password='StrongStaff2026!', is_staff=True)
        supervisor.groups.add(Group.objects.get(name='Time Supervisor'))
        supervisor.allowed_branches.add(self.branch)
        self.client.force_login(supervisor)
        self.assertEqual(self.client.get(reverse('time-control')).status_code, 200)
        self.assertEqual(self.client.get(reverse('employee-new')).status_code, 403)
        self.assertEqual(self.client.get(reverse('export-download')).status_code, 200)
        self.assertRedirects(self.client.post(reverse('time-action', args=[self.employee.pk, 'start'])), reverse('time-control'))

    def test_attendance_info_is_optional_for_manual_entry_and_correction(self):
        self.client.force_login(self.admin)
        day = timezone.localdate() - timedelta(days=3)
        response = self.client.post(reverse('time-entry-new'), {
            'employee': str(self.employee.pk), 'date': day.isoformat(),
            'start_time': '09:00', 'end_time': '17:00',
        })
        self.assertRedirects(response, reverse('time-control'))
        record = AttendanceRecord.objects.get(employee=self.employee, work_date=day)
        self.assertEqual(AttendanceAuditLog.objects.get(attendance=record).info, '')
        response = self.client.post(reverse('attendance-correction', args=[record.pk]), {
            'clock_in': f'{day.isoformat()}T09:00',
            'clock_out': f'{day.isoformat()}T18:00',
        })
        self.assertRedirects(response, reverse('attendance-list'))
        self.assertEqual(AttendanceAuditLog.objects.filter(attendance=record, info='').count(), 2)

    def test_employee_edit_returns_to_the_page_that_opened_it(self):
        self.client.force_login(self.admin)
        edit = reverse('employee-edit', args=[self.employee.pk])
        profile = reverse('admin-employee-profile', args=[self.employee.pk])
        listing = reverse('employee-list') + '?q=Test'
        payload = {
            'name': self.employee.name,
            'branch': str(self.branch.pk), 'position': self.employee.position,
            'username': self.user.username, 'password': '', 'is_active': 'on',
        }
        self.assertEqual(self.client.get(edit, {'next': listing}).context['return_url'], listing)
        self.assertRedirects(self.client.post(edit, {**payload, 'next': listing}), listing)
        self.assertEqual(self.client.get(edit, {'next': profile}).context['return_url'], profile)
        self.assertRedirects(self.client.post(edit, {**payload, 'next': profile}), profile)
        self.assertEqual(self.client.get(edit, {'next': '//example.com'}).context['return_url'], reverse('employee-list'))

    def test_dashboard_shortcuts_navigate_to_section_before_opening_drawer(self):
        self.client.force_login(self.admin)
        dashboard = self.client.get(reverse('dashboard'))
        self.assertContains(dashboard, reverse('time-control') + '?open=add-time')
        self.assertContains(dashboard, reverse('employee-list') + '?open=add-employee')
        self.assertContains(self.client.get(reverse('time-control')), 'data-drawer-key="add-time"')
        self.assertContains(self.client.get(reverse('employee-list')), 'data-drawer-key="add-employee"')

    def test_employee_list_views_profile_and_profile_edits_in_drawer(self):
        self.client.force_login(self.admin)
        profile = reverse('admin-employee-profile', args=[self.employee.pk])
        edit = reverse('employee-edit', args=[self.employee.pk])
        listing = self.client.get(reverse('employee-list'))
        self.assertContains(listing, f'href="{profile}" aria-label="View {self.employee.name}"')
        self.assertNotContains(listing, edit)
        self.assertContains(self.client.get(profile), f'data-drawer-open href="{edit}?next=')

        payload = {
            'name': 'Updated Worker',
            'branch': str(self.branch.pk), 'position': self.employee.position,
            'username': self.user.username, 'password': '', 'is_active': 'on',
        }
        headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        response = self.client.post(edit, payload, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['message'], 'Updated Worker was updated.')
        self.assertNotIn('navigate', response.json())
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.name, 'Updated Worker')

        response = self.client.post(edit, {**payload, 'branch': str(self.other_branch.pk)}, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['navigate'], reverse('employee-list'))

    def test_growing_lists_and_profile_history_show_twenty_five_per_page(self):
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse('employee-list')), 'class="pagination"')
        zone = timezone.get_current_timezone()
        for index in range(26):
            Employee.objects.create(
                name=f'Page Worker {index:02d}', branch=self.branch,
            )
            day = timezone.localdate() - timedelta(days=index + 1)
            start = timezone.make_aware(datetime.combine(day, time(9)), zone)
            AttendanceRecord.objects.create(
                employee=self.employee, branch=self.branch, clock_in=start,
                clock_out=start + timedelta(hours=8),
            )
        employees = self.client.get(reverse('employee-list'))
        self.assertEqual(len(employees.context['employees']), 25)
        self.assertEqual(self.client.get(reverse('employee-list') + '?page=2').context['page'].paginator.count, 28)
        self.assertContains(employees, 'aria-label="Next page"')
        self.assertEqual(len(self.client.get(reverse('time-control')).context['rows']), 25)
        self.assertEqual(len(self.client.get(reverse('attendance-list')).context['rows']), 25)
        self.assertEqual(len(self.client.get(reverse('admin-employee-profile', args=[self.employee.pk])).context['recent_records']), 25)
        self.client.force_login(self.user)
        self.assertEqual(len(self.client.get(reverse('employee-home')).context['recent_records']), 25)
        self.assertEqual(len(self.client.get(reverse('employee-home') + '?page=2').context['recent_records']), 1)

    def test_page_size_and_numbered_navigation_keep_attendance_filters(self):
        self.client.force_login(self.admin)
        zone = timezone.get_current_timezone()
        for index in range(130):
            day = timezone.localdate() - timedelta(days=index + 1)
            start = timezone.make_aware(datetime.combine(day, time(9)), zone)
            AttendanceRecord.objects.create(
                employee=self.employee, branch=self.branch, clock_in=start,
                clock_out=start + timedelta(hours=8),
            )
        path = reverse('attendance-list')
        filtered = f'{path}?employee={self.employee.pk}&per_page=25&page=3'
        response = self.client.get(filtered)
        self.assertEqual(len(response.context['rows']), 25)
        self.assertEqual(list(response.context['page_numbers']), [1, 2, 3, 4, 5])
        self.assertContains(response, f'employee={self.employee.pk}&amp;per_page=25&amp;page=4')
        self.assertContains(response, 'aria-current="page">3</span>')
        self.assertContains(response, 'data-page-query=')
        larger = self.client.get(f'{path}?employee={self.employee.pk}&per_page=50&page=2')
        self.assertEqual(len(larger.context['rows']), 50)
        self.assertEqual(larger.context['page_size'], 50)
        self.assertContains(larger, '<option value="50" selected>50</option>')
        self.assertEqual(self.client.get(f'{path}?per_page=9999').context['page_size'], 25)
        self.assertNotContains(response, '<option value="12"')

    def test_correction_returns_to_source_and_rejects_external_next(self):
        self.client.force_login(self.admin)
        day = timezone.localdate() - timedelta(days=1)
        start = timezone.make_aware(datetime.combine(day, time(9)), timezone.get_current_timezone())
        record = AttendanceRecord.objects.create(
            employee=self.employee, branch=self.branch, clock_in=start,
            clock_out=start + timedelta(hours=8),
        )
        correction = reverse('attendance-correction', args=[record.pk])
        profile = reverse('admin-employee-profile', args=[self.employee.pk]) + '?page=2'
        filtered_list = reverse('attendance-list') + f'?employee={self.employee.pk}&page=2'
        for source in (profile, filtered_list, reverse('time-control') + '?page=2'):
            response = self.client.get(correction, {'next': source})
            self.assertEqual(response.context['return_url'], source)
            self.assertContains(response, f'href="{source.replace("&", "&amp;")}"')
        self.assertEqual(self.client.get(correction, {'next': '//example.com'}).context['return_url'], reverse('attendance-list'))
        response = self.client.post(correction, {
            'clock_in': f'{day.isoformat()}T09:00',
            'clock_out': f'{day.isoformat()}T17:30',
            'next': profile,
        })
        self.assertRedirects(response, profile)

    def test_drawer_add_employee_returns_json_and_validation_stays_in_form(self):
        self.client.force_login(self.admin)
        headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        invalid = self.client.post(reverse('employee-new'), {'name': 'New Worker'}, **headers)
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, 'form-panel')
        response = self.client.post(reverse('employee-new'), {
            'name': 'New Worker',
            'branch': str(self.branch.pk), 'position': 'Chef',
            'username': 'newworker99', 'password': 'StrongNew2026!', 'is_active': 'on',
        }, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['ok'], True)
        created = Employee.objects.get(account__username='newworker99')
        self.assertEqual(created.name, 'New Worker')

    def test_drawer_add_time_shift_and_branch_return_json(self):
        self.client.force_login(self.admin)
        headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        day = timezone.localdate() - timedelta(days=2)
        response = self.client.post(reverse('time-entry-new'), {
            'employee': str(self.employee.pk), 'date': day.isoformat(),
            'start_time': '09:00', 'end_time': '17:00',
        }, **headers)
        self.assertEqual(response.json()['ok'], True)
        self.assertTrue(AttendanceRecord.objects.filter(employee=self.employee, work_date=day).exists())
        tomorrow = timezone.localdate() + timedelta(days=1)
        response = self.client.post(reverse('schedule-new', args=[self.employee.pk]), {
            'date': tomorrow.isoformat(), 'start_time': '09:00', 'end_time': '17:00',
        }, **headers)
        self.assertEqual(response.json()['ok'], True)
        self.assertTrue(ShiftSchedule.objects.filter(employee=self.employee, date=tomorrow).exists())
        response = self.client.post(reverse('branch-new'), {
            'name': 'New Branch',
            'default_start_time': '09:00', 'is_active': 'on',
        }, **headers)
        self.assertEqual(response.json()['ok'], True)
        self.assertEqual(self.client.session['workspace_branch'], str(Branch.objects.get(name='New Branch').pk))

    def test_employee_clock_requires_accurate_location_inside_assigned_branch(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('clock-in'), follow=True)
        self.assertContains(response, 'data-location-result="location-unavailable"')
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.employee).exists())
        response = self.client.post(reverse('clock-in'), {'latitude': '41.4', 'longitude': '69.3', 'accuracy': '5'}, follow=True)
        self.assertContains(response, 'data-location-result="location-outside"')
        response = self.client.post(reverse('clock-in'), {'latitude': '41.4', 'longitude': '69.3', 'accuracy': '150'}, follow=True)
        self.assertContains(response, 'data-location-result="location-outside"')
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.employee).exists())
        response = self.client.post(reverse('clock-in'), {**self.location, 'accuracy': '150'}, follow=True)
        self.assertContains(response, 'data-location-result="location-imprecise"')
        response = self.client.post(reverse('clock-in'), {'latitude': '41.311531', 'longitude': '69.240562', 'accuracy': '60'}, follow=True)
        self.assertContains(response, 'data-location-result="location-imprecise"')
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.employee).exists())
        self.client.post(reverse('clock-in'), self.location)
        self.assertTrue(AttendanceRecord.objects.filter(employee=self.employee, clock_out__isnull=True).exists())
        self.client.post(reverse('clock-out'), {'latitude': '41.4', 'longitude': '69.3', 'accuracy': '5'})
        self.assertTrue(AttendanceRecord.objects.filter(employee=self.employee, clock_out__isnull=True).exists())
        self.client.post(reverse('clock-out'), self.location)
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.employee, clock_out__isnull=True).exists())
        self.branch.latitude = None
        self.branch.longitude = None
        self.branch.save(update_fields=['latitude', 'longitude'])
        self.client.post(reverse('clock-in'), self.location)
        self.assertFalse(AttendanceRecord.objects.filter(employee=self.employee, clock_out__isnull=True).exists())

    def test_employee_home_shows_live_shift_then_completed_hours(self):
        self.client.force_login(self.user)
        record = AttendanceRecord.objects.create(
            employee=self.employee, branch=self.branch,
            clock_in=timezone.now() - timedelta(hours=1),
        )
        response = self.client.get(reverse('employee-home'))
        self.assertContains(response, 'data-shift-progress')
        self.assertContains(response, 'clock-out-button')
        self.assertContains(response, str(round(record.clock_in.timestamp() * 1000)))
        self.client.post(reverse('clock-out'), self.location)
        response = self.client.get(reverse('employee-home'))
        self.assertNotContains(response, 'data-shift-progress')
        self.assertContains(response, 'Last completed shift')
        self.assertContains(response, 'shift-progress--idle')

    def test_viewer_can_export_only_assigned_branch_and_cannot_select_another(self):
        call_command('setup_roles', verbosity=0)
        self.user.groups.add(Group.objects.get(name='Attendance Viewer'))
        self.user.allowed_branches.add(self.branch)
        outsider = Employee.objects.create(name='Other branch employee', branch=self.other_branch)
        now = timezone.now()
        AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=now, clock_out=now + timedelta(hours=1))
        AttendanceRecord.objects.create(employee=outsider, branch=self.other_branch, clock_in=now, clock_out=now + timedelta(hours=1))
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('select-workspace'), {'branch': str(self.other_branch.pk)}).status_code, 404)
        self.assertEqual(self.client.post(reverse('select-workspace'), {'branch': 'all'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('admin-employee-profile', args=[outsider.pk])).status_code, 404)
        response = self.client.get(reverse('export-download'))
        self.assertIn(b'Test Worker', response.content)
        self.assertNotIn(b'Other branch employee', response.content)
        self.assertContains(self.client.get(reverse('dashboard')), 'My attendance')
        self.assertContains(self.client.get(reverse('employee-home')), 'Workspace')

    def test_superuser_can_view_all_branches_and_language_can_switch(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse('select-workspace'), {'branch': 'all'}), reverse('dashboard'))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['active_count'], 2)
        self.assertContains(response, 'value="all" selected')
        self.assertContains(response, 'data-theme-toggle')
        self.client.post(reverse('set_language'), {'language': 'uz', 'next': reverse('dashboard')})
        self.assertContains(self.client.get(reverse('dashboard')), 'Umumiy ko‘rinish')
        self.assertContains(self.client.get(reverse('dashboard')), '<html lang="uz">')
        self.assertContains(self.client.get(reverse('export-page')), 'Eksport')
        self.client.post(reverse('set_language'), {'language': 'ru', 'next': reverse('dashboard')})
        self.assertContains(self.client.get(reverse('dashboard')), 'Обзор')
        self.assertContains(self.client.get(reverse('dashboard')), '<html lang="ru">')

    def test_attendance_page_offers_both_filtered_downloads(self):
        self.client.force_login(self.admin)
        now = timezone.now() - timedelta(hours=2)
        AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=now, clock_out=now + timedelta(hours=1))
        AttendanceRecord.objects.create(employee=self.other_employee, branch=self.branch, clock_in=now, clock_out=now + timedelta(hours=1))
        day = timezone.localtime(now).date().isoformat()
        filters = {'employee': str(self.employee.pk), 'start_date': day, 'end_date': day}
        page = self.client.get(reverse('attendance-list'), filters)
        self.assertEqual(page.content.decode().count('download-menu__trigger'), 1)
        self.assertContains(page, 'format=csv')
        self.assertContains(page, 'format=xlsx')
        self.assertIn(str(self.employee.pk), page.content.decode())
        csv_data = self.client.get(reverse('export-download'), {**filters, 'format': 'csv'}).content
        self.assertIn(b'Test Worker,worker', csv_data)
        self.assertNotIn(b'Other Worker', csv_data)
        workbook = load_workbook(BytesIO(self.client.get(reverse('export-download'), {**filters, 'format': 'xlsx'}).content), read_only=True)
        rows = list(workbook.active.values)
        workbook.close()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][0], 'Test Worker')

    def test_viewer_exports_excel_for_assigned_branch(self):
        call_command('setup_roles', verbosity=0)
        self.user.groups.add(Group.objects.get(name='Attendance Viewer'))
        self.user.allowed_branches.add(self.branch)
        now = timezone.now() - timedelta(hours=2)
        AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=now, clock_out=now + timedelta(hours=1))
        outsider = Employee.objects.create(name='Other branch employee', branch=self.other_branch)
        AttendanceRecord.objects.create(employee=outsider, branch=self.other_branch, clock_in=now, clock_out=now + timedelta(hours=1))
        self.client.force_login(self.user)
        response = self.client.get(reverse('export-download'), {'format': 'xlsx'})
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(response.content), read_only=True, data_only=True)
        rows = list(workbook.active.values)
        workbook.close()
        self.assertEqual(rows[1][1], 'worker')
        self.assertEqual(rows[1][2].date(), timezone.localtime(now).date())
        self.assertIsInstance(rows[1][3], datetime)
        self.assertEqual(rows[1][5], 'Main Restaurant')
        self.assertEqual(len(rows), 2)

    def test_export_escapes_spreadsheet_formulas_in_employee_names(self):
        self.employee.name = '=1+1'
        self.employee.save(update_fields=['name'])
        now = timezone.now() - timedelta(hours=2)
        AttendanceRecord.objects.create(employee=self.employee, branch=self.branch, clock_in=now, clock_out=now + timedelta(hours=1))
        self.client.force_login(self.admin)
        csv_data = self.client.get(reverse('export-download')).content.decode('utf-8-sig')
        self.assertIn("'=1+1,worker", csv_data)
        workbook = load_workbook(BytesIO(self.client.get(reverse('export-download'), {'format': 'xlsx'}).content))
        self.assertEqual(workbook.active['A2'].value, "'=1+1")
        self.assertEqual(workbook.active['A2'].data_type, 's')
        workbook.close()
