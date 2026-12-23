"""{% asset 'photos/app.js' %} – adres pliku statycznego z wersją (datą zmiany pliku).

Dzięki temu przeglądarka pobiera nową wersję skryptu / stylów od razu po zmianie,
zamiast używać starej kopii z pamięci podręcznej.
"""
import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def asset(path):
    url = static(path)
    found = finders.find(path)
    if found and os.path.exists(found):
        return f'{url}?v={int(os.path.getmtime(found))}'
    return url
