from django import template

from auditlog.models import LogEntry
from teams.permissions import is_authorized_superuser

register = template.Library()


@register.simple_tag
def recent_audit_entries(user):
    return LogEntry.objects.all()[:10] if is_authorized_superuser(user) else []
