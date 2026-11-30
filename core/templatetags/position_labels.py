from django import template

from core.positions import position_label


register = template.Library()
register.filter('position_label', position_label)
