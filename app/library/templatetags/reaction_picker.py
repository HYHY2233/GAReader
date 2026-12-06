from django import template

from library.reaction_catalog import CATALOG


register = template.Library()


@register.simple_tag
def reader_reaction_catalog():
    return CATALOG
