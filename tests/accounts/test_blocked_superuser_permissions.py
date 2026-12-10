"""Account blocking takes precedence over the superuser permission shortcut."""
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase


User = get_user_model()


class BlockedSuperuserPermissionTests(SimpleTestCase):
    def test_blocked_superuser_is_denied_by_sync_permission_checks(self):
        """Catches superuser shortcuts granting model, object, or module access."""
        user = User(is_active=True, is_staff=True, is_superuser=True, is_blocked=True)
        for obj in (None, User(pk=123)):
            with self.subTest(obj=obj):
                self.assertFalse(user.has_perm('accounts.view_user', obj))
                self.assertFalse(user.has_perms(['accounts.view_user'], obj))
        self.assertFalse(user.has_module_perms('accounts'))

    def test_blocked_superuser_is_denied_by_async_permission_checks(self):
        """Catches async APIs retaining a bypass after synchronous checks are fixed."""
        user = User(is_active=True, is_staff=True, is_superuser=True, is_blocked=True)
        for obj in (None, User(pk=123)):
            with self.subTest(obj=obj):
                self.assertFalse(async_to_sync(user.ahas_perm)('accounts.view_user', obj))
                self.assertFalse(async_to_sync(user.ahas_perms)(['accounts.view_user'], obj))
        self.assertFalse(async_to_sync(user.ahas_module_perms)('accounts'))

    def test_unblocked_active_superuser_retains_sync_and_async_permissions(self):
        """Catches denying all superusers instead of only blocked accounts."""
        user = User(is_active=True, is_staff=True, is_superuser=True, is_blocked=False)
        for obj in (None, User(pk=123)):
            with self.subTest(obj=obj):
                self.assertTrue(user.has_perm('accounts.view_user', obj))
                self.assertTrue(user.has_perms(['accounts.view_user'], obj))
                self.assertTrue(async_to_sync(user.ahas_perm)('accounts.view_user', obj))
                self.assertTrue(async_to_sync(user.ahas_perms)(['accounts.view_user'], obj))
        self.assertTrue(user.has_module_perms('accounts'))
        self.assertTrue(async_to_sync(user.ahas_module_perms)('accounts'))
