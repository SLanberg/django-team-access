"""Public HTTP contracts for customer commands and their audit side effects."""
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from auditlog.models import LogEntry
from accounts.models import User
from tests.helpers import CustomerAdminSetup, create_account


class CustomerOperationTests(CustomerAdminSetup, TestCase):
    def url(self, operation, target=None):
        return reverse(f'admin:accounts_customer_{operation}', args=[(target or self.customer).pk])

    def test_authorized_customer_read_records_view(self):
        """Catches successful customer reads by ordinary staff escaping the audit trail."""
        self.grant('view_customer')
        self.assertEqual(self.client.get(self.url('change')).status_code, 200)
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action, 'VIEW')
        self.assertEqual(entry.actor_id, self.staff.pk)
        self.assertEqual(entry.team_name, self.team.name)
        self.assertEqual(entry.object_type, 'accounts.user')
        self.assertEqual(entry.object_id, str(self.customer.pk))

    def test_authorized_customer_creation_and_deletion_record_actor_and_target(self):
        """Catches permitted non-superuser writes creating no durable audit history."""
        self.grant('add_customer', 'delete_customer')
        response = self.client.post(reverse('admin:accounts_customer_add'), {
            'email': 'new-audited-client@example.com', 'first_name': 'New',
            'last_name': 'Client', 'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        customer = User.objects.get(email='new-audited-client@example.com')
        target_id = customer.pk
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action, 'CREATE')
        self.assertEqual(entry.object_id, str(target_id))
        self.assertEqual(self.client.post(self.url('delete', customer), {'post': 'yes'}).status_code, 302)
        self.assertFalse(User.objects.filter(pk=target_id).exists())
        entries = list(LogEntry.objects.order_by('pk'))
        self.assertEqual([entry.action for entry in entries], ['CREATE', 'DELETE'])
        for entry in entries:
            self.assertEqual(entry.actor_id, self.staff.pk)
            self.assertEqual(entry.user_email, self.staff.email)
            self.assertEqual(entry.team_name, self.team.name)
            self.assertEqual(entry.object_type, 'accounts.user')
            self.assertEqual(entry.object_id, str(target_id))

    def test_block_permission_blocks_customer_and_records_actor(self):
        """Catches authorized blocking that does not persist or record an audit event."""
        self.grant('block_customer')

        response = self.client.post(self.url('block'))

        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_blocked)
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action, 'BLOCK')
        self.assertEqual(entry.object_id, str(self.customer.pk))
        self.assertEqual(entry.user_email, self.staff.email)

    def test_unblock_permission_unblocks_customer_and_records_actor(self):
        """Catches authorized unblocking that leaves the account blocked or unaudited."""
        User.objects.filter(pk=self.customer.pk).update(is_blocked=True)
        self.grant('unblock_customer')

        response = self.client.post(self.url('unblock'))

        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action, 'UNBLOCK')
        self.assertEqual(entry.object_id, str(self.customer.pk))
        self.assertEqual(entry.user_email, self.staff.email)

    def test_block_rejects_missing_edit_unblock_and_export_permissions(self):
        """Catches another customer permission being accepted as block permission."""
        for permissions in ((), ('change_customer',), ('unblock_customer',), ('export_customer',)):
            with self.subTest(permissions=permissions):
                self.grant(*permissions)

                response = self.client.post(self.url('block'))

                self.assertEqual(response.status_code, 403)
                self.customer.refresh_from_db()
                self.assertFalse(self.customer.is_blocked)
                self.assertFalse(LogEntry.objects.exists())

    def test_unblock_rejects_missing_edit_block_and_export_permissions(self):
        """Catches block or general edit access also authorizing unblocking."""
        User.objects.filter(pk=self.customer.pk).update(is_blocked=True)
        for permissions in ((), ('change_customer',), ('block_customer',), ('export_customer',)):
            with self.subTest(permissions=permissions):
                self.grant(*permissions)

                response = self.client.post(self.url('unblock'))

                self.assertEqual(response.status_code, 403)
                self.customer.refresh_from_db()
                self.assertTrue(self.customer.is_blocked)
                self.assertFalse(LogEntry.objects.exists())

    def test_export_rejects_missing_edit_block_and_unblock_permissions(self):
        """Catches customer data downloads authorized by a different permission."""
        for permissions in ((), ('change_customer',), ('block_customer',), ('unblock_customer',)):
            with self.subTest(permissions=permissions):
                self.grant(*permissions)

                response = self.client.post(self.url('export'))

                self.assertEqual(response.status_code, 403)
                self.customer.refresh_from_db()
                self.assertFalse(self.customer.is_blocked)
                self.assertFalse(LogEntry.objects.exists())

    def test_customer_commands_cannot_target_staff_even_with_permission(self):
        """Catches customer permissions allowing changes or exports of staff accounts."""
        self.grant('block_customer', 'unblock_customer', 'export_customer')
        before = User.objects.filter(pk=self.other_staff.pk).values().get()
        for operation in ('block', 'unblock', 'export'):
            with self.subTest(operation=operation):
                response = self.client.post(self.url(operation, self.other_staff))

                self.assertEqual(response.status_code, 404)
                self.assertEqual(User.objects.filter(pk=self.other_staff.pk).values().get(), before)
                self.assertFalse(LogEntry.objects.exists())

    def test_staff_blocking_routes_hide_staff_without_customer_permissions(self):
        """Catches customer block routes exposing or mutating staff targets."""
        before = User.objects.filter(pk=self.other_staff.pk).values().get()
        for operation in ('block', 'unblock'):
            with self.subTest(operation=operation):
                response = self.client.post(self.url(operation, self.other_staff))

                self.assertEqual(response.status_code, 404)
                self.assertEqual(User.objects.filter(pk=self.other_staff.pk).values().get(), before)
        self.assertFalse(LogEntry.objects.exists())

    def test_staff_export_is_denied_without_export_permission(self):
        """Catches staff data leaking through a customer URL without export permission."""
        before = User.objects.filter(pk=self.other_staff.pk).values().get()

        response = self.client.post(self.url('export', self.other_staff))

        self.assertEqual(response.status_code, 403)
        self.assertEqual(User.objects.filter(pk=self.other_staff.pk).values().get(), before)
        self.assertFalse(LogEntry.objects.exists())

    def test_get_and_missing_csrf_cannot_execute_commands(self):
        """Catches unsafe links and POST handlers exempted from CSRF protection."""
        self.grant('block_customer', 'unblock_customer', 'export_customer')
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.staff)
        for operation in ('block', 'unblock', 'export'):
            self.assertEqual(self.client.get(self.url(operation)).status_code, 405)
            self.assertEqual(csrf_client.post(self.url(operation)).status_code, 403)
        self.assertFalse(LogEntry.objects.exists())

    def test_export_allowlist_and_private_audit(self):
        """Catches credential leakage and customer values copied into export logs."""
        self.grant('export_customer')
        response = self.client.post(self.url('export'))
        self.assertEqual(response.json(), {
            'id': self.customer.pk, 'email': 'client@example.com',
            'first_name': 'Alex', 'last_name': 'Rivera',
            'is_active': True, 'is_blocked': False,
            'created_at': self.customer.created_at.isoformat(), 'last_login': None,
        })
        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('attachment;', response['Content-Disposition'])
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action, 'EXPORT')
        self.assertEqual(entry.object_id, str(self.customer.pk))
        self.assertEqual(entry.user_email, self.staff.email)
        self.assertEqual(entry.object_repr, f'Customer #{self.customer.pk}')
        self.assertEqual(entry.changes, {'object_type': 'accounts.user'})

    def test_failed_block_audit_leaves_customer_unchanged(self):
        """Catches block completing when its required audit write fails."""
        self.grant('block_customer')
        User.objects.filter(pk=self.customer.pk).update(is_blocked=False)

        with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                self.client.post(self.url('block'))

        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_failed_unblock_audit_leaves_customer_unchanged(self):
        """Catches unblock completing when its required audit write fails."""
        self.grant('unblock_customer')
        User.objects.filter(pk=self.customer.pk).update(is_blocked=True)

        with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                self.client.post(self.url('unblock'))

        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_failed_export_audit_leaves_customer_unchanged(self):
        """Catches export completing when its required audit write fails."""
        self.grant('export_customer')
        User.objects.filter(pk=self.customer.pk).update(is_blocked=False)

        with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                self.client.post(self.url('export'))

        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_repeated_commands_do_not_audit_non_changes(self):
        """Catches reporting a successful transition when state was already requested."""
        self.grant('block_customer', 'unblock_customer')
        for operation in ('block', 'unblock'):
            self.client.post(self.url(operation))
            self.client.post(self.url(operation))
        self.assertEqual(list(LogEntry.objects.order_by('pk').values_list('action', flat=True)), ['BLOCK', 'UNBLOCK'])

    def test_superusers_are_not_customer_targets(self):
        """Catches superuser identities being treated as customer targets."""
        root = create_account('root@example.com', is_staff=True, is_superuser=True)
        self.grant('block_customer', 'unblock_customer', 'export_customer')
        for operation in ('block', 'unblock', 'export'):
            self.assertEqual(self.client.post(self.url(operation, root)).status_code, 404)
        self.assertFalse(LogEntry.objects.exists())

    def test_revoked_team_cannot_block_unblock_or_export_customers(self):
        """Catches old permissions remaining usable after team deactivation."""
        self.grant('block_customer', 'unblock_customer', 'export_customer')
        self.team.is_active = False
        self.team.save()
        for operation in ('block', 'unblock', 'export'):
            self.assertEqual(self.client.post(self.url(operation)).status_code, 403)
        self.assertFalse(LogEntry.objects.exists())

    def test_editor_can_unblock_on_save_with_unblock_permission(self):
        """Catches an authorized checkbox save being ignored or missing its audit event."""
        User.objects.filter(pk=self.customer.pk).update(is_blocked=True)
        self.grant('change_customer', 'unblock_customer')
        response = self.client.post(reverse('admin:accounts_customer_change', args=[self.customer.pk]), {
            'email': self.customer.email, 'first_name': 'Alex', 'last_name': 'Rivera',
            'is_active': 'on', 'is_blocked': '', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)
        self.assertEqual(LogEntry.objects.get().action, 'UNBLOCK')

    def test_customer_page_offers_only_authorized_commands(self):
        """Catches broken command forms or exposing sibling operations in the UI."""
        self.grant('view_customer', 'block_customer', 'export_customer')
        response = self.client.get(reverse('admin:accounts_customer_change', args=[self.customer.pk]))
        self.assertContains(response, 'type="checkbox" name="is_blocked"')
        self.assertNotContains(response, self.url('block'))
        self.assertContains(response, self.url('export'))
        self.assertNotContains(response, self.url('unblock'))
