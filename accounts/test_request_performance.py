"""Request reuse and bounded customer navigation contracts."""
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import User
from accounts.testing import create_account
from teams.models import Team
from teams.permissions import has_active_team
from teams.request_access import RequestAccessMiddleware
from teams.services import set_membership


class RequestAuthorizationTests(TestCase):
    def setUp(self):
        self.team = Team.objects.create(name='Support')
        self.group = Group.objects.create(name='Support permissions')
        self.permission = Permission.objects.get(codename='view_customer')
        self.group.permissions.add(self.permission)
        self.team.groups.add(self.group)
        self.user = create_account(is_staff=True, team=self.team)

    def run_request(self, view, method='get'):
        return RequestAccessMiddleware(view)(getattr(RequestFactory(), method)('/'))

    def test_reads_reuse_results_only_within_one_request(self):
        """Catches repeated reads and user-level caches surviving revocation."""
        def view(request):
            self.assertTrue(has_active_team(self.user))
            self.assertTrue(self.user.has_perm('accounts.view_customer'))
            with self.assertNumQueries(0):
                self.assertTrue(has_active_team(self.user))
                self.assertTrue(self.user.has_perm('accounts.view_customer'))
        self.run_request(view)
        self.team.groups.remove(self.group)
        self.run_request(lambda request: self.assertFalse(
            self.user.has_perm('accounts.view_customer')))

    def test_group_and_membership_changes_invalidate_request_results(self):
        """Catches stale grants after changes made inside a request."""
        root = create_account('root@example.com', is_staff=True, is_superuser=True)
        def view(request):
            self.assertTrue(self.user.has_perm('accounts.view_customer'))
            self.group.permissions.clear()
            self.assertFalse(self.user.has_perm('accounts.view_customer'))
            self.group.permissions.add(self.permission)
            self.assertTrue(self.user.has_perm('accounts.view_customer'))
            self.assertTrue(has_active_team(self.user))
            set_membership(actor=root, user=self.user, team=None)
            self.assertFalse(has_active_team(self.user))
            self.assertFalse(self.user.has_perm('accounts.view_customer'))
        self.run_request(view)

    def test_mutations_read_current_grants(self):
        """Catches safe-request reuse accidentally authorizing mutations."""
        def view(request):
            self.assertTrue(self.user.has_perm('accounts.view_customer'))
            # Bulk writes deliberately bypass model signals.
            self.team.groups.through.objects.all().delete()
            self.assertFalse(self.user.has_perm('accounts.view_customer'))
        self.run_request(view, 'post')

    def test_membership_command_rechecks_team_activation(self):
        """Catches a cached team result authorizing a command after deactivation."""
        lead = create_account('lead@example.com', is_staff=True,
                              is_team_lead=True, team=self.team)
        available = create_account('available@example.com', is_staff=True)
        def view(request):
            self.assertTrue(has_active_team(lead))
            Team.objects.filter(pk=self.team.pk).update(is_active=False)
            with self.assertRaises(PermissionDenied):
                set_membership(actor=lead, user=available, team=self.team)
            available.refresh_from_db()
            self.assertIsNone(available.team_id)
        self.run_request(view)


class CustomerCursorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = create_account('root@example.com', is_staff=True, is_superuser=True)
        User.objects.bulk_create([
            User(email=f'customer{i:03}@example.com', first_name='Customer', last_name='Test')
            for i in range(205)
        ])

    def test_next_and_previous_preserve_subset_without_counts_or_offsets(self):
        """Catches skipped/duplicate rows, staff leakage, and unbounded SQL."""
        self.client.force_login(self.root)
        url = reverse('admin:accounts_customer_changelist')
        with CaptureQueriesContext(connection) as queries:
            first = self.client.get(url)
            first_list = first.context['cl']
            second = self.client.get(url + first_list.next_url)
            second_list = second.context['cl']
            last = self.client.get(url + second_list.next_url)
            previous = self.client.get(url + second_list.previous_url)
        first_emails = [row.email for row in first_list.result_list]
        second_emails = [row.email for row in second_list.result_list]
        last_emails = [row.email for row in last.context['cl'].result_list]
        self.assertEqual(len(first_emails), 100)
        self.assertEqual(len(second_emails), 100)
        self.assertEqual(len(last_emails), 5)
        self.assertEqual(first_emails + second_emails + last_emails,
                         [f'customer{i:03}@example.com' for i in range(205)])
        self.assertEqual([row.email for row in previous.context['cl'].result_list], first_emails)
        self.assertIsNone(last.context['cl'].next_url)
        sql = ' '.join(query['sql'].upper() for query in queries)
        self.assertNotIn('COUNT(', sql)
        self.assertNotIn('OFFSET', sql)

    def test_show_all_and_page_numbers_cannot_remove_bounds(self):
        """Catches the admin show-all escape hatch restoring a full-table read."""
        self.client.force_login(self.root)
        response = self.client.get(reverse('admin:accounts_customer_changelist'), {'all': '', 'p': 999999})
        self.assertEqual(len(response.context['cl'].result_list), 100)
