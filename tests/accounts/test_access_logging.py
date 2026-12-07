import io
import json
from contextlib import redirect_stderr
from logging.config import dictConfig

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import path, reverse

from config.access_logging import deny_access
from accounts.models import User


def uncaught_denial(request, pk):
    raise PermissionDenied('sensitive exception text')


def explicit_denial(request, pk):
    deny_access(request=request, target=pk, reason='not_authorized')


urlpatterns = [
    path('uncaught/<int:pk>/', uncaught_denial, name='uncaught'),
    path('explicit/<int:pk>/', explicit_denial, name='explicit'),
]


class AccessLoggingTests(TestCase):
    def setUp(self):
        self.actor = User.objects.create_user(email='denied@example.com', password='secret', first_name='Denied', last_name='Actor', is_staff=True)
        self.client.force_login(self.actor)

    def stderr_for(self, action):
        stream = io.StringIO()
        try:
            with redirect_stderr(stream):
                dictConfig(settings.LOGGING)
                result = action()
        finally:
            dictConfig(settings.LOGGING)
        return result, stream.getvalue().splitlines()

    @override_settings(ROOT_URLCONF=__name__)
    def test_explicit_and_uncaught_denials_emit_one_safe_stderr_record(self):
        """Catches missing hook records, duplicate Django warnings, and payload leaks."""
        for route, operation, reason in (
            ('explicit', 'explicit', 'not_authorized'),
            ('uncaught', 'uncaught', 'permission_denied'),
        ):
            with self.subTest(route=route):
                response, lines = self.stderr_for(lambda: self.client.post(
                    reverse(route, args=[42]) + '?export=private-export-data',
                    {'password': 'private-password', 'body': 'private-request-body'},
                ))
                self.assertEqual(response.status_code, 403)
                self.assertEqual(len(lines), 1)
                self.assertEqual(json.loads(lines[0]), {
                    'event': 'access_denied', 'actor_id': self.actor.pk,
                    'operation': operation, 'target': '42', 'reason': reason,
                })

    def test_real_admin_export_denial_is_logged(self):
        """Catches explicit admin commands bypassing the common helper."""
        response, lines = self.stderr_for(lambda: self.client.post(
            reverse('admin:accounts_customer_export', args=[42]),
        ))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), {
            'event': 'access_denied', 'actor_id': self.actor.pk,
            'operation': 'admin:accounts_customer_export', 'target': '42', 'reason': 'export_permission_required',
        })

    def test_visibility_checks_and_admin_index_are_silent(self):
        """Catches logging routine false permission checks while rendering controls."""
        def browse():
            self.assertFalse(self.actor.has_perm('accounts.export_customer'))
            return self.client.get(reverse('admin:index'))
        response, lines = self.stderr_for(browse)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(lines, [])
