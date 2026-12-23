from django import template

register = template.Library()


@register.filter
def pl(count, forms):
    """Polska odmiana: {{ n|pl:"zdjęcie,zdjęcia,zdjęć" }} → „1 zdjęcie”, „3 zdjęcia”, „5 zdjęć”."""
    one, few, many = forms.split(',')
    try:
        n = abs(int(count))
    except (TypeError, ValueError):
        return many
    if n == 1:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many
