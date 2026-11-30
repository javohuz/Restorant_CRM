from pathlib import Path
import environ
from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env(DJANGO_DEBUG=(bool, False))
environ.Env.read_env(BASE_DIR / '.env')

SECRET_KEY = env('DJANGO_SECRET_KEY')
DEBUG = env.bool('DJANGO_DEBUG', default=False)
ALLOWED_HOSTS = env.list('DJANGO_ALLOWED_HOSTS', default=['127.0.0.1', 'localhost'])
CSRF_TRUSTED_ORIGINS = env.list('DJANGO_CSRF_TRUSTED_ORIGINS', default=[])
TELEGRAM_BOT_TOKEN = env('TELEGRAM_BOT_TOKEN', default='')
TELEGRAM_WEBHOOK_SECRET = env('TELEGRAM_WEBHOOK_SECRET', default='')
TELEGRAM_MINI_APP_URL = env('TELEGRAM_MINI_APP_URL', default='')

INSTALLED_APPS = [
    'jazzmin', 'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'core',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'core.middleware.TelegramAccountSyncMiddleware',
    'core.middleware.EmployeePasswordChangeMiddleware',
    'core.middleware.NgrokAssetInliningMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.debug',
        'django.template.context_processors.request',
        'django.template.context_processors.i18n',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'
DATABASES = {'default': env.db('DATABASE_URL')}
AUTH_USER_MODEL = 'core.User'
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
]
LANGUAGE_CODE = 'en-us'
LANGUAGES = [('en', 'English'), ('uz', 'O‘zbek'), ('ru', 'Русский'), ('ja', '日本語')]
LOCALE_PATHS = [BASE_DIR / 'locale']
TIME_ZONE = 'Asia/Tashkent'
USE_I18N = True
USE_TZ = True
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = '/login/'
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
CSRF_FAILURE_VIEW = 'core.views.csrf_failure'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'

JAZZMIN_SETTINGS = {
    'site_title': 'Jingiskan',
    'site_header': 'Jingiskan',
    'site_brand': 'Jingiskan',
    'site_logo': 'core/mee-checklist-clock-original.png',
    'login_logo': 'core/mee-checklist-clock-original.png',
    'site_icon': 'core/mee-checklist-clock-original.png',
    'welcome_sign': _('Restaurant administration'),
    'copyright': 'Jingiskan',
    'show_sidebar': True,
    'navigation_expanded': True,
    'use_google_fonts_cdn': False,
    'custom_css': 'core/jazzmin.css',
    'custom_js': 'core/password_toggle.js',
    'topmenu_links': [
        {'name': _('Workspace'), 'url': 'dashboard'},
        {'name': _('Time control'), 'url': 'time-control'},
    ],
    'custom_links': {
        'core': [
            {'name': _('Time control'), 'url': 'time-control', 'icon': 'fas fa-clock'},
            {'name': _('Workspace'), 'url': 'dashboard', 'icon': 'fas fa-chart-bar'},
        ],
    },
    'icons': {
        'core': 'fas fa-utensils',
        'core.branch': 'fas fa-store',
        'core.employee': 'fas fa-users',
        'core.attendancerecord': 'fas fa-clock',
        'core.shiftschedule': 'fas fa-calendar-alt',
        'core.attendanceauditlog': 'fas fa-clipboard-list',
        'core.user': 'fas fa-user-shield',
    },
}
JAZZMIN_UI_TWEAKS = {
    'theme': 'flatly',
    'navbar': 'navbar-dark navbar-primary',
    'sidebar': 'sidebar-dark-primary',
    'accent': 'accent-primary',
    'sidebar_nav_flat_style': True,
    'navbar_fixed': True,
}
