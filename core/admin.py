import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from .csv_export import attendance_csv
from .forms import BranchForm
from .models import AttendanceAuditLog, AttendanceRecord, Branch, Employee, Position, ShiftSchedule, TelegramIdentity, User
from .telegram import bot_api


logger = logging.getLogger(__name__)


def refresh_telegram_keyboard(identity_id):
    if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_MINI_APP_URL.startswith('https://'):
        return
    from .telegram_views import _quick_keyboard

    identity = TelegramIdentity.objects.select_related('user').filter(pk=identity_id).first()
    if identity is None:
        return
    try:
        bot_api('sendMessage', {
            'chat_id': identity.telegram_id,
            'text': 'Your linked website account was updated. Open the Mini App to continue.',
            'reply_markup': _quick_keyboard(identity.user),
        })
    except RuntimeError:
        logger.warning('Could not refresh Telegram keyboard after admin account change')


WORKSPACE_PERMISSION_LABELS = {
    'workspace_dashboard': _('View workspace dashboard'),
    'workspace_time_view': _('View time control'),
    'workspace_time_manage': _('Start, stop, and add work time'),
    'workspace_employees_view': _('View employees and schedules'),
    'workspace_employees_manage': _('Manage employees and schedules'),
    'workspace_attendance_view': _('View attendance'),
    'workspace_attendance_correct': _('Correct attendance'),
    'workspace_export': _('Export attendance CSV'),
    'workspace_branches': _('Manage branches'),
}


def permission_label(permission):
    model = permission.content_type.model_class()
    model_name = str(model._meta.verbose_name) if model else permission.content_type.model
    if permission.codename in WORKSPACE_PERMISSION_LABELS and permission.content_type.app_label == 'core':
        action = str(WORKSPACE_PERMISSION_LABELS[permission.codename])
    else:
        operation = permission.codename.split('_', 1)[0]
        patterns = {
            'add': _('Can add %(name)s'),
            'change': _('Can change %(name)s'),
            'delete': _('Can delete %(name)s'),
            'view': _('Can view %(name)s'),
        }
        action = str(patterns[operation]) % {'name': model_name} if operation in patterns else permission.name
    return f'{permission.content_type.app_label} | {model_name} | {action}'


@admin.register(TelegramIdentity)
class TelegramIdentityAdmin(admin.ModelAdmin):
    list_display = ['telegram_id', 'username', 'user', 'last_signed_in_user', 'last_signed_in_at', 'last_seen_at']
    list_select_related = ['user', 'last_signed_in_user']
    search_fields = ['telegram_id', 'username', 'user__username', 'last_signed_in_user__username']
    readonly_fields = ['telegram_id', 'username', 'first_name', 'last_name', 'last_signed_in_user', 'last_signed_in_at', 'created_at', 'last_seen_at']
    autocomplete_fields = ['user']

    def save_model(self, request, obj, form, change):
        previous_user_id = TelegramIdentity.objects.filter(pk=obj.pk).values_list('user_id', flat=True).first() if change else None
        if previous_user_id != obj.user_id:
            obj.pending_clock_action = ''
            obj.pending_clock_requested_at = None
            obj.pending_clock_user = None
        super().save_model(request, obj, form, change)
        if previous_user_id != obj.user_id:
            transaction.on_commit(lambda identity_id=obj.pk: refresh_telegram_keyboard(identity_id))

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


class BranchScopedAdmin:
    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if request.user.is_superuser:
            return queryset
        branches = request.user.allowed_branches.all()
        if self.model is Branch:
            return queryset.filter(pk__in=branches)
        return queryset.filter(branch__in=branches)


@admin.register(Branch)
class BranchAdmin(BranchScopedAdmin, admin.ModelAdmin):
    form = BranchForm
    list_display = ['name', 'latitude', 'longitude', 'allowed_radius_m', 'is_active', 'employee_count']
    list_filter = ['is_active']
    search_fields = ['name', 'address']

    def has_add_permission(self, request):
        return request.user.is_superuser

    @admin.display(description=_('Employees'))
    def employee_count(self, obj):
        return obj.employees.count()


@admin.register(User)
class UserAdminConfig(UserAdmin):
    list_display = ['username', 'email', 'telegram_id_display', 'is_staff', 'is_active']
    search_fields = ['username', 'email']
    ordering = ['username']
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        (_('Personal information'), {'fields': ('first_name', 'last_name', 'email')}),
        (_('Restaurant employee'), {'fields': ('employee_profile_link',)}),
        (_('Telegram'), {'fields': ('telegram_id_display',)}),
        (_('Permissions'), {'fields': ('is_active', 'is_staff', 'is_superuser', 'must_change_password', 'allowed_branches', 'groups', 'user_permissions')}),
        (_('Important dates'), {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = ((None, {'classes': ('wide',), 'fields': ('username', 'email', 'password1', 'password2', 'is_staff', 'is_superuser', 'allowed_branches')}),)
    filter_horizontal = ['allowed_branches', 'groups', 'user_permissions']
    readonly_fields = ['telegram_id_display', 'employee_profile_link']

    @admin.display(description=_('Employee profile'))
    def employee_profile_link(self, obj):
        if not obj.pk:
            return '—'
        employee = Employee.objects.filter(account=obj).first()
        if employee:
            url = reverse('admin:core_employee_change', args=[employee.pk])
            return format_html('<a href="{}">{}</a>', url, _('Edit employee profile'))
        url = reverse('admin:core_employee_add') + '?' + urlencode({'account': str(obj.pk)})
        return format_html('<a href="{}">{}</a>', url, _('Create employee profile'))

    @admin.display(description=_('Telegram ID'))
    def telegram_id_display(self, obj):
        identity = TelegramIdentity.objects.filter(user=obj).first() if obj.pk else None
        if identity is None:
            return '—'
        return format_html('<a href="{}">{}</a>', reverse('admin:core_telegramidentity_change', args=[identity.pk]), identity.telegram_id)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if field and db_field.name == 'user_permissions':
            field.queryset = field.queryset.select_related('content_type')
            field.label_from_instance = permission_label
        return field

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not obj.is_staff and hasattr(obj, 'employee_profile'):
            employee = obj.employee_profile
            if employee.is_active != obj.is_active:
                employee.is_active = obj.is_active
                employee.save(update_fields=['is_active'])


@admin.register(Employee)
class EmployeeAdmin(BranchScopedAdmin, admin.ModelAdmin):
    list_display = ['name', 'branch', 'position', 'account', 'is_active']
    list_filter = ['branch', 'is_active']
    search_fields = ['name', 'account__username']
    autocomplete_fields = ['account']

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'account':
            accounts = User.objects.all()
            if not request.user.is_superuser:
                accounts = accounts.filter(is_staff=False).filter(
                    Q(employee_profile__branch__in=request.user.allowed_branches.all()) | Q(employee_profile__isnull=True)
                )
            kwargs['queryset'] = accounts
        if db_field.name == 'branch' and not request.user.is_superuser:
            kwargs['queryset'] = request.user.allowed_branches.all()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        old_branch_id = Employee.objects.filter(pk=obj.pk).values_list('branch_id', flat=True).first() if change else None
        super().save_model(request, obj, form, change)
        if old_branch_id and old_branch_id != obj.branch_id:
            ShiftSchedule.objects.filter(employee=obj, date__gt=timezone.localdate()).update(branch=obj.branch)
        if not change and obj.account_id and obj.account.last_login is None:
            User.objects.filter(pk=obj.account_id).update(must_change_password=True)
        if obj.account and not obj.account.is_staff and obj.account.is_active != obj.is_active:
            obj.account.is_active = obj.is_active
            obj.account.save(update_fields=['is_active'])


@admin.register(Position)
class PositionAdmin(admin.ModelAdmin):
    list_display = ['name']
    search_fields = ['name']

    def save_model(self, request, obj, form, change):
        old_name = Position.objects.filter(pk=obj.pk).values_list('name', flat=True).first() if change else None
        with transaction.atomic():
            super().save_model(request, obj, form, change)
            if old_name and old_name != obj.name:
                Employee.objects.filter(position__iexact=old_name).update(position=obj.name)


@admin.register(ShiftSchedule)
class ShiftScheduleAdmin(BranchScopedAdmin, admin.ModelAdmin):
    list_display = ['employee', 'branch', 'date', 'start_time', 'end_time']
    list_filter = ['branch', 'date', 'employee']
    search_fields = ['employee__name', 'employee__account__username']
    autocomplete_fields = ['employee']
    exclude = ['branch']

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'employee' and not request.user.is_superuser:
            kwargs['queryset'] = Employee.objects.filter(branch__in=request.user.allowed_branches.all())
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        return ['employee', 'branch'] if obj else []

    def save_model(self, request, obj, form, change):
        if not change:
            obj.branch = obj.employee.branch
        super().save_model(request, obj, form, change)


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ['employee', 'branch', 'work_date', 'clock_in', 'clock_out']
    list_filter = ['branch', 'employee', 'clock_in']
    readonly_fields = ['employee', 'branch', 'work_date', 'clock_in', 'clock_out', 'merged_segments', 'created_at', 'updated_at']
    actions = ['export_selected_csv']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description=_('Export selected attendance as CSV'))
    def export_selected_csv(self, request, queryset):
        return attendance_csv(queryset)


@admin.register(AttendanceAuditLog)
class AttendanceAuditLogAdmin(admin.ModelAdmin):
    list_display = ['attendance', 'admin', 'changed_at']
    readonly_fields = ['attendance', 'admin', 'old_values', 'new_values', 'info', 'changed_at']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False
