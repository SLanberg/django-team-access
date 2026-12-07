"""Public HTTP contracts for customer commands and their audit side effects."""
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from auditlog.models import LogEntry
from accounts.models import User
from . import test_admin_boundaries


class CustomerOperationTests(TestCase):
    setUpTestData = classmethod(test_admin_boundaries.CustomerAdminTests.setUpTestData.__func__)
    setUp = test_admin_boundaries.CustomerAdminTests.setUp
    grant = test_admin_boundaries.CustomerAdminTests.grant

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

    def test_each_permission_authorizes_only_its_operation(self):
        """Catches general edit or sibling command permissions authorizing a command."""
        for operation in ('block', 'unblock', 'export'):
            for grant in (None, 'change_customer', 'block_customer', 'unblock_customer', 'export_customer'):
                with self.subTest(operation=operation, grant=grant):
                    User.objects.filter(pk=self.customer.pk).update(is_blocked=operation == 'unblock')
                    LogEntry.objects.all().delete()
                    self.grant(*([grant] if grant else []))
                    response = self.client.post(self.url(operation))
                    allowed = grant == f'{operation}_customer'
                    self.assertEqual(response.status_code, (200 if operation == 'export' else 302) if allowed else 403)
                    self.customer.refresh_from_db()
                    self.assertEqual(self.customer.is_blocked, (operation == 'block') if allowed and operation != 'export' else operation == 'unblock')
                    self.assertEqual(LogEntry.objects.count(), int(allowed))
                    if allowed:
                        entry = LogEntry.objects.get()
                        self.assertEqual(entry.action, operation.upper())
                        self.assertEqual(entry.object_id, str(self.customer.pk))
                        self.assertEqual(entry.user_email, self.staff.email)

    def test_staff_targets_are_rejected_with_and_without_permission(self):
        """Catches shared-table URLs exporting or changing staff accounts."""
        for operation in ('block', 'unblock', 'export'):
            for granted in (False, True):
                self.grant(*([f'{operation}_customer'] if granted else []))
                before = User.objects.filter(pk=self.other_staff.pk).values().get()
                response = self.client.post(self.url(operation, self.other_staff))
                self.assertEqual(response.status_code, 404 if granted or operation != 'export' else 403)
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
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('attachment;', response['Content-Disposition'])
        entry = LogEntry.objects.get()
        self.assertEqual(entry.object_repr, f'Customer #{self.customer.pk}')
        self.assertEqual(entry.changes, {'object_type': 'accounts.user'})

    def test_audit_failure_rolls_back_changes_and_prevents_export(self):
        """Catches state commits or downloadable exports when audit recording fails."""
        self.grant('block_customer', 'unblock_customer', 'export_customer')
        for operation in ('block', 'unblock', 'export'):
            User.objects.filter(pk=self.customer.pk).update(is_blocked=operation == 'unblock')
            with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
                with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                    self.client.post(self.url(operation))
            self.customer.refresh_from_db()
            self.assertEqual(self.customer.is_blocked, operation == 'unblock')
        self.assertFalse(LogEntry.objects.exists())

    def test_repeated_commands_do_not_audit_non_changes(self):
        """Catches reporting a successful transition when state was already requested."""
        self.grant('block_customer', 'unblock_customer')
        for operation in ('block', 'unblock'):
            self.client.post(self.url(operation))
            self.client.post(self.url(operation))
        self.assertEqual(list(LogEntry.objects.order_by('pk').values_list('action', flat=True)), ['BLOCK', 'UNBLOCK'])

    def test_superusers_are_not_customer_targets_and_revoked_team_denies_operations(self):
        """Catches superuser target leakage and stale team authorization."""
        from tests.helpers import create_account
        root = create_account('root@example.com', is_staff=True, is_superuser=True)
        self.grant('block_customer', 'unblock_customer', 'export_customer')
        for operation in ('block', 'unblock', 'export'):
            self.assertEqual(self.client.post(self.url(operation, root)).status_code, 404)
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
