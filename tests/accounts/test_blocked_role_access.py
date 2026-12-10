"""Blocking overrides role shortcuts, including views added in the future."""
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import path

from accounts.middleware import BlockedAccountMiddleware
from accounts.models import User
from auditlog.templatetags.auditlog_tags import recent_audit_entries
from teams.permissions import can_manage_membership
from accounts.blocking import can_set_blocked
from tests.helpers import create_account


def role_only_view(request):
    return HttpResponse('Privileged action' if request.user.is_superuser else 'Public')


urlpatterns = [path('role-only/', role_only_view)]


class BlockedRoleAccessTests(SimpleTestCase):
    def test_all_registered_admin_permission_hooks_deny_blocked_superuser(self):
        """Catches direct role grants even when hooks are called outside an HTTP view."""
        request = RequestFactory().get('/admin/')
        request.user = User(is_active=True, is_staff=True, is_superuser=True, is_blocked=True)
        for model, model_admin in admin.site._registry.items():
            for hook in ('has_module_permission', 'has_view_permission', 'has_add_permission',
                         'has_change_permission', 'has_delete_permission'):
                with self.subTest(model=model._meta.label, hook=hook):
                    self.assertFalse(getattr(model_admin, hook)(request))

    def test_blocked_team_lead_cannot_use_role_based_admin_permissions(self):
        """Catches falling back to team-lead access after denying superuser access."""
        request = RequestFactory().get('/admin/')
        request.user = User(is_active=True, is_staff=True, is_team_lead=True, is_blocked=True)
        for model_admin in admin.site._registry.values():
            self.assertFalse(model_admin.has_module_permission(request))
            self.assertFalse(model_admin.has_add_permission(request))

    def test_blocked_superuser_cannot_read_recent_audit_entries_or_issue_commands(self):
        """Catches data disclosure and command authorization outside permission hooks."""
        actor = User(is_active=True, is_staff=True, is_superuser=True, is_blocked=True)
        target = User(is_staff=True)
        self.assertEqual(recent_audit_entries(actor), [])
        self.assertEqual(recent_audit_entries(AnonymousUser()), [])
        self.assertFalse(can_set_blocked(actor, target, 'block'))
        self.assertFalse(can_manage_membership(actor, target, None))

    def test_global_guard_preserves_public_and_unblocked_requests(self):
        """Catches indiscriminately denying public traffic or authorized superusers."""
        guard = BlockedAccountMiddleware(lambda request: HttpResponse('Allowed'))
        for user in (AnonymousUser(), User(is_active=True, is_superuser=True)):
            request = RequestFactory().get('/')
            request.user = user
            self.assertEqual(guard(request).status_code, 200)

    def test_global_guard_never_calls_a_view_for_a_blocked_identity(self):
        """Catches new role-only views running before the global blocking check."""
        def forbidden_view(request):
            self.fail('A blocked identity reached the view.')

        guard = BlockedAccountMiddleware(forbidden_view)
        for is_superuser in (False, True):
            for method in ('get', 'post'):
                with self.subTest(is_superuser=is_superuser, method=method):
                    request = getattr(RequestFactory(), method)('/role-only/')
                    request.user = User(is_active=True, is_blocked=True, is_superuser=is_superuser)
                    self.assertEqual(guard(request).status_code, 403)

    def test_superuser_access_requires_an_active_unblocked_account(self):
        """Catches treating the stored role alone as authorization."""
        self.assertTrue(User(is_superuser=True, is_active=True).is_authorized_superuser)
        self.assertFalse(User(is_superuser=True, is_active=False).is_authorized_superuser)
        self.assertFalse(User(is_superuser=True, is_blocked=True).is_authorized_superuser)
        self.assertFalse(User(is_superuser=False).is_authorized_superuser)


@override_settings(
    ROOT_URLCONF=__name__,
    AUTHENTICATION_BACKENDS=['django.contrib.auth.backends.ModelBackend'],
)
class BlockedRequestAccessTests(TestCase):
    def test_existing_session_cannot_reach_role_only_view_after_blocking(self):
        """Catches a future role-only view bypassing blocking through another backend."""
        user = create_account(is_staff=True, is_superuser=True)
        self.client.force_login(user)
        self.assertContains(self.client.get('/role-only/'), 'Privileged action')
        User.objects.filter(pk=user.pk).update(is_blocked=True)
        for method in ('get', 'post'):
            with self.subTest(method=method):
                response = getattr(self.client, method)('/role-only/')
                self.assertEqual(response.status_code, 403)
                self.assertNotContains(response, 'Privileged action', status_code=403)

    def test_unblocking_restores_access_without_changing_the_superuser_role(self):
        """Catches permanently clearing the role or denying access after unblocking."""
        user = create_account(is_staff=True, is_superuser=True, is_blocked=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get('/role-only/').status_code, 403)
        User.objects.filter(pk=user.pk).update(is_blocked=False)
        self.assertContains(self.client.get('/role-only/'), 'Privileged action')
