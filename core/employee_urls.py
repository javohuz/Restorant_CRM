from django.urls import path

from . import telegram_views, views

urlpatterns = [
    path('telegram/', telegram_views.mini_app, name='telegram-mini-app'),
    path('telegram/auth/', telegram_views.mini_app_auth, name='telegram-auth'),
    path('telegram/link/', telegram_views.mini_app_link, name='telegram-link'),
    path('telegram/switch/', telegram_views.mini_app_switch, name='telegram-switch'),
    path('telegram/webhook/', telegram_views.bot_webhook, name='telegram-webhook'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('', views.employee_home, name='employee-home'),
    path('profile/', views.employee_profile, name='employee-profile'),
    path('profile/change-password/', views.employee_password_change, name='employee-password-change'),
    path('clock-in/', views.clock_in, name='clock-in'),
    path('clock-out/', views.clock_out, name='clock-out'),
]
