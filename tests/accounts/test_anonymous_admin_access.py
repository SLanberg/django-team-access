"""Anonymous visitors may reach login without gaining admin permissions."""
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase


class AnonymousAdminAccessTests(SimpleTestCase):
    def test_registered_admin_permission_hooks_deny_anonymous_visitors(self):
        """Catches role checks crashing on AnonymousUser while building login context."""
        request = RequestFactory().get('/admin/login/')
        request.user = AnonymousUser()
        for model, model_admin in admin.site._registry.items():
            for hook in ('has_module_permission', 'has_view_permission', 'has_add_permission',
                         'has_change_permission', 'has_delete_permission'):
                with self.subTest(model=model._meta.label, hook=hook):
                    self.assertFalse(getattr(model_admin, hook)(request))
