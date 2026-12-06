"""Authorization reuse lasts only for a safe request, never for a user session."""
from contextlib import contextmanager
from contextvars import ContextVar

from django.db.models.signals import m2m_changed, post_delete, post_save

_state = ContextVar('team_request_access', default=None)


def cached(key, load):
    state = _state.get()
    if state is None:
        return load()
    if key not in state:
        state[key] = load()
    return state[key]


def invalidate(**kwargs):
    state = _state.get()
    if state is not None:
        state.clear()


@contextmanager
def fresh_authorization():
    token = _state.set(None)
    try:
        yield
    finally:
        _state.reset(token)


class RequestAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _state.set({} if request.method in ('GET', 'HEAD', 'OPTIONS') else None)
        try:
            response = self.get_response(request)
            # TemplateResponse rendering must also remain inside the request scope.
            if hasattr(response, 'render'):
                response.render()
            return response
        finally:
            _state.reset(token)


def connect_invalidation():
    from django.contrib.auth.models import Group, Permission
    from accounts.models import Customer, StaffMembership, User
    from .models import Team

    for model in (User, Customer, StaffMembership, Team, Group, Permission):
        post_save.connect(invalidate, sender=model, weak=False)
        post_delete.connect(invalidate, sender=model, weak=False)
    for through in (Team.groups.through, Group.permissions.through,
                    User.groups.through, User.user_permissions.through):
        m2m_changed.connect(invalidate, sender=through, weak=False)
