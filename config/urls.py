from django.contrib import admin
from django.urls import include, path
from django.utils.translation import gettext_lazy as _

admin.site.site_header = _('Jingiskan administration')
admin.site.site_title = _('Jingiskan administration')
urlpatterns = [
    path('i18n/', include('django.conf.urls.i18n')),
    path('django-admin/', admin.site.urls),
    path('admin/', include('core.admin_urls')),
    path('', include('core.employee_urls')),
]
