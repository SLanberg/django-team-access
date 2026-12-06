"""Minimal, payload-free records for authorization failures."""
import json
import logging

from django.core.exceptions import PermissionDenied
from django.utils.deprecation import MiddlewareMixin


logger = logging.getLogger('access_denials')


def log_denial(*, actor, operation, target, reason):
    logger.warning(json.dumps({
        'event': 'access_denied', 'actor_id': getattr(actor, 'pk', None),
        'operation': operation, 'target': str(target) if target is not None else None,
        'reason': reason,
    }))


def request_operation(request):
    match = getattr(request, 'resolver_match', None)
    return match.view_name if match else 'unknown'


def deny_access(*, target, reason, request=None, actor=None, operation=None):
    """Derive HTTP operations from routes; service calls supply actor and operation."""
    if request is not None:
        actor = getattr(request, 'user', None)
        operation = request_operation(request)
    elif operation is None:
        raise ValueError('Service denials require an operation.')
    log_denial(actor=actor, operation=operation, target=target, reason=reason)
    exception = PermissionDenied(reason)
    exception.access_denial_logged = True
    raise exception


class AccessDenialMiddleware(MiddlewareMixin):
    def process_exception(self, request, exception):
        if isinstance(exception, PermissionDenied) and not getattr(exception, 'access_denial_logged', False):
            match = request.resolver_match
            kwargs = match.kwargs if match else {}
            target = next((kwargs[key] for key in ('object_id', 'pk', 'id') if key in kwargs), None)
            log_denial(
                actor=getattr(request, 'user', None),
                operation=request_operation(request),
                target=target, reason='permission_denied',
            )
            exception.access_denial_logged = True
        # Preserve Django's normal 403 response handling.
        return None


class SkipPermissionDenied(logging.Filter):
    """Django's default 403 warning duplicates the structured denial record."""
    def filter(self, record):
        return not (record.exc_info and isinstance(record.exc_info[1], PermissionDenied)
                    and getattr(record.exc_info[1], 'access_denial_logged', False))
