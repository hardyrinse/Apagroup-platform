from django import template
from django.utils.html import format_html

from core.i18n import tr

register = template.Library()
register.simple_tag(tr, name="tr")


@register.simple_tag(takes_context=True)
def document_link(context, doc):
    if not doc:
        return ""
    if doc.status != "cleared":
        return format_html("{} · {}", doc.original_name, tr("Quarantined", "En quarantaine"))
    return format_html(
        '<a href="{}">{} · v{}</a>',
        doc.download_url(context["lang"]),
        doc.original_name,
        doc.version,
    )
