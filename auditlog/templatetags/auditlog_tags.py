from django import template

from auditlog.models import LogEntry

register = template.Library()


@register.simple_tag
def recent_audit_entries(user):
    return LogEntry.objects.all()[:10] if user.is_superuser else []
