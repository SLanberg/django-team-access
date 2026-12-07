"""Authorization contracts for the two operational admin workflows."""
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from teams.models import Team
from accounts.models import User
from tests.helpers import create_account, PASSWORD


class CustomerAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.team = Team.objects.create(name='Customer operations')
        cls.staff = create_account('operator@example.com', is_staff=True, team=cls.team)
        cls.customer = create_account('client@example.com')
        cls.other_staff = create_account('colleague@example.com', is_staff=True)
        cls.group = Group.objects.create(name='Customer editors')
        cls.team.groups.add(cls.group)

    def setUp(self):
        self.client.force_login(self.staff)

    def grant(self, *codes):
        self.group.permissions.set(Permission.objects.filter(
            content_type__app_label='accounts', codename__in=codes))

    def test_customer_editor_can_edit_customer_but_cannot_promote_or_assign_them(self):
        """Catches denying ordinary staff work or accepting injected authority fields."""
        self.grant('change_customer')
        url = reverse('admin:accounts_customer_change', args=[self.customer.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {
            'email': self.customer.email, 'first_name': 'Updated', 'last_name': 'Client',
            'is_active': 'on', 'is_blocked': 'on', 'is_staff': 'on', 'is_superuser': 'on',
            'team': self.team.pk, 'is_team_lead': 'on', 'password': 'forged',
            'groups': [self.group.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.first_name, 'Updated')
        self.assertFalse(self.customer.is_blocked)
        self.assertFalse(self.customer.is_staff)
        self.assertFalse(self.customer.is_superuser)
        self.assertFalse(self.customer.is_team_lead)
        self.assertIsNone(self.customer.team_id)
        self.assertTrue(self.customer.check_password(PASSWORD))
        self.assertFalse(self.customer.groups.exists())

    def test_customer_permissions_cannot_edit_staff_or_use_full_account_editor(self):
        """Catches a shared-table object URL bypassing customer scoping."""
        self.grant('change_customer', 'change_user', 'change_staffmembership')
        before = User.objects.filter(pk=self.other_staff.pk).values().get()
        for route in ('accounts_customer', 'accounts_user', 'accounts_staffmembership'):
            response = self.client.post(reverse(f'admin:{route}_change', args=[self.other_staff.pk]), {
                'team': self.team.pk, 'is_superuser': 'on', 'first_name': 'Stolen', '_save': 'Save',
            })
            self.assertIn(response.status_code, (302, 403, 404))
        self.assertEqual(User.objects.filter(pk=self.other_staff.pk).values().get(), before)

    def test_legacy_user_permission_and_revoked_team_do_not_authorize_customer_work(self):
        """Catches reusing change_user or retaining access after team revocation."""
        url = reverse('admin:accounts_customer_change', args=[self.customer.pk])
        self.grant('change_user')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.grant('view_customer')
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'first_name': 'Forged'}).status_code, 403)
        self.grant('change_customer')
        self.team.is_active = False
        self.team.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_customer_creation_and_deletion_use_separate_permissions(self):
        """Catches change access implicitly granting creation or destructive actions."""
        add_url = reverse('admin:accounts_customer_add')
        self.grant('change_customer')
        self.assertEqual(self.client.post(add_url, {}).status_code, 403)
        self.grant('add_customer')
        response = self.client.post(add_url, {
            'email': 'new-client@example.com', 'first_name': 'New', 'last_name': 'Client',
            'is_active': 'on', 'is_staff': 'on', 'is_superuser': 'on',
            'team': self.team.pk, 'password': 'forged', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        customer = User.objects.get(email='new-client@example.com')
        self.assertFalse(customer.is_staff)
        self.assertFalse(customer.is_superuser)
        self.assertIsNone(customer.team_id)
        self.assertFalse(customer.has_usable_password())
        delete_url = reverse('admin:accounts_customer_delete', args=[customer.pk])
        self.assertEqual(self.client.post(delete_url, {'post': 'yes'}).status_code, 403)
        self.grant('delete_customer')
        self.assertEqual(self.client.post(delete_url, {'post': 'yes'}).status_code, 302)
        self.assertFalse(User.objects.filter(pk=customer.pk).exists())

    def test_customer_list_excludes_staff_even_with_all_customer_permissions(self):
        """Catches staff identities leaking through the shared-table customer list."""
        self.grant('view_customer', 'change_customer', 'delete_customer')
        response = self.client.get(reverse('admin:accounts_customer_changelist'))
        self.assertContains(response, self.customer.email)
        self.assertNotContains(response, self.staff.email)
        self.assertNotContains(response, self.other_staff.email)
