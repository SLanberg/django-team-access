"""Reject blocked identities before any view can grant access by role."""
from django.http import HttpResponseForbidden

from config.access_logging import log_denial


class BlockedAccountMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and request.user.is_blocked:
            log_denial(actor=request.user, operation='request', target=None, reason='account_blocked')
            return HttpResponseForbidden('Account blocked.')
        return self.get_response(request)
