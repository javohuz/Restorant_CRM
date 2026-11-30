from django.utils.translation import gettext_lazy as _


DEFAULT_POSITION_LABELS = {
    'Manager': _('Manager'),
    'Cashier': _('Cashier'),
    'Chef': _('Chef'),
    'Cleaner': _('Cleaner'),
    'Waiter': _('Waiter'),
}


def position_label(name):
    return str(DEFAULT_POSITION_LABELS.get(name, name))
