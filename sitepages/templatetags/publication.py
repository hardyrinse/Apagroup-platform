from django import template
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html_join

from sitepages.models import Page

register = template.Library()


@register.simple_tag(takes_context=True)
def published_links(context, placement):
    """Resolve optional additions once per rendered public page."""
    if not context.get("canonical"):
        return ""
    request = context["request"]
    if not hasattr(request, "featured_links"):
        request.featured_links = list(
            Page.objects.filter(
                Q(menu=True) | Q(footer=True),
                Q(kind="section") | Q(date__lte=timezone.localdate()),
                active=True,
            )
        )
    return format_html_join(
        "\n",
        '<a href="{}">{}</a>',
        (
            (p.url(request.lang), p.label(request.lang))
            for p in request.featured_links
            if getattr(p, placement)
        ),
    )
