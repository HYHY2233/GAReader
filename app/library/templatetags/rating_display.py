"""Display the existing 1–5 score; never change aggregation or stored votes."""
from decimal import Decimal, InvalidOperation
from django import template

register = template.Library()


@register.filter
def star_width(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return '0'
        return format(min(Decimal(5), max(Decimal(0), number)) * 20, '.2f')
    except (InvalidOperation, ValueError, TypeError):
        return '0'
