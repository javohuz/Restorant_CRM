from django.urls import path

from . import views

urlpatterns = [
    path('login/', views.login_view, {'admin_only': True}, name='admin-login'),
    path('logout/', views.logout_view, name='admin-logout'),
    path('', views.dashboard, name='dashboard'),
    path('workspace/', views.select_workspace, name='select-workspace'),
    path('branches/', views.branch_list, name='branch-list'),
    path('branches/new/', views.branch_new, name='branch-new'),
    path('branches/<uuid:pk>/edit/', views.branch_edit, name='branch-edit'),
    path('time-control/', views.time_control, name='time-control'),
    path('time-control/add/', views.time_entry_new, name='time-entry-new'),
    path('time-control/<uuid:employee_pk>/<str:action>/', views.time_action, name='time-action'),
    path('employees/', views.employee_list, name='employee-list'),
    path('employees/new/', views.employee_new, name='employee-new'),
    path('employees/<uuid:pk>/', views.admin_employee_profile, name='admin-employee-profile'),
    path('employees/<uuid:pk>/edit/', views.employee_edit, name='employee-edit'),
    path('employees/<uuid:employee_pk>/shifts/new/', views.schedule_new, name='schedule-new'),
    path('employees/<uuid:employee_pk>/shifts/<uuid:pk>/edit/', views.schedule_edit, name='schedule-edit'),
    path('employees/<uuid:employee_pk>/shifts/<uuid:pk>/delete/', views.schedule_delete, name='schedule-delete'),
    path('attendance/', views.attendance_list, name='attendance-list'),
    path('attendance/<uuid:pk>/correct/', views.attendance_correction, name='attendance-correction'),
    path('export/', views.export_page, name='export-page'),
    path('export/download/', views.export_download, name='export-download'),
]
