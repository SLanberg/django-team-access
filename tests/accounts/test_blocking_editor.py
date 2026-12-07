"""Blocking checkboxes save authorized changes and preserve account details."""
from unittest.mock import patch
from django.test import TestCase
from django.urls import reverse
from auditlog.models import LogEntry
from accounts.models import User
from tests.helpers import BlockingSetup


class BlockingEditorTests(BlockingSetup, TestCase):
    def test_customer_grant_and_own_team_role_allow_blocking_without_identity_edits(self):
        """Catches immediate changes, missing Save, and unauthorized identity edits."""
        User.objects.filter(pk=self.other_staff.pk).update(team=self.team)
        self.other_staff.refresh_from_db()
        self.grant('block_customer', 'unblock_customer', 'block_staffmembership', 'unblock_staffmembership')
        for actor, target, section in ((self.operator, self.customer, 'customer'),
                                       (self.lead, self.other_staff, 'staffmembership')):
            self.client.force_login(actor)
            page = reverse(f'admin:accounts_{section}_change', args=[target.pk])
            original_email, original_team = target.email, target.team_id
            response = self.client.get(page)
            self.assertContains(response, 'type="checkbox" name="is_blocked"')
            self.assertContains(response, 'name="_save"')
            self.assertNotContains(response, 'Block account')
            target.refresh_from_db()
            self.assertFalse(target.is_blocked)
            LogEntry.objects.all().delete()
            for blocked, action in ((True, 'BLOCK'), (False, 'UNBLOCK')):
                data = {'_save': 'Save', 'email': 'forged@example.com', 'team': self.team.pk}
                if blocked:
                    data['is_blocked'] = 'on'
                response = self.client.post(page, data)
                self.assertEqual(response.status_code, 302)
                target.refresh_from_db()
                self.assertEqual(target.is_blocked, blocked)
                self.assertEqual(target.email, original_email)
                self.assertEqual(target.team_id, original_team)
                self.assertEqual(LogEntry.objects.filter(action=action, object_id=str(target.pk)).count(), 1)

    def test_superuser_page_offers_blocking_checkbox(self):
        """Catches retaining the old read-only field and action button."""
        self.client.force_login(self.root)
        response = self.client.get(reverse('admin:accounts_user_change', args=[self.other_root.pk]))
        self.assertContains(response, 'type="checkbox" name="is_blocked"')
        self.assertNotContains(response, 'Block account')

    def test_block_only_grant_cannot_unblock_using_forged_checkbox_submission(self):
        """Catches a block grant also permitting the reverse transition."""
        self.grant('block_customer', 'change_customer', 'view_customer')
        User.objects.filter(pk=self.customer.pk).update(is_blocked=True)
        self.client.force_login(self.operator)
        page = reverse('admin:accounts_customer_change', args=[self.customer.pk])
        response = self.client.get(page)
        self.assertNotContains(response, 'name="is_blocked"')
        response = self.client.post(page, {
            'email': self.customer.email, 'first_name': self.customer.first_name,
            'last_name': self.customer.last_name, 'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_blocked)
        self.assertFalse(LogEntry.objects.filter(action='UNBLOCK').exists())

    def test_checkbox_and_profile_edits_save_together_with_distinct_audit_events(self):
        """Catches dropping other edits or treating blocking as an ordinary UPDATE."""
        self.client.force_login(self.root)
        page = reverse('admin:accounts_customer_change', args=[self.customer.pk])
        data = {'email': self.customer.email, 'first_name': 'Updated',
                'last_name': self.customer.last_name, 'is_active': 'on',
                'is_blocked': 'on', '_save': 'Save'}
        response = self.client.post(page, data)
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_blocked)
        self.assertEqual(self.customer.first_name, 'Updated')
        self.assertEqual(LogEntry.objects.filter(action='BLOCK').count(), 1)
        update = LogEntry.objects.get(action='UPDATE')
        self.assertEqual(update.changes['changes']['first_name']['after'], 'Updated')
        self.assertNotIn('is_blocked', update.changes['changes'])
        self.client.post(page, data)
        self.assertEqual(LogEntry.objects.filter(action='BLOCK').count(), 1)

    def test_checkbox_audit_failure_rolls_back_the_save(self):
        """Catches a blocked account being persisted without its audit event."""
        User.objects.filter(pk=self.other_staff.pk).update(team=self.team)
        self.grant('block_staffmembership')
        self.client.force_login(self.lead)
        page = reverse('admin:accounts_staffmembership_change', args=[self.other_staff.pk])
        with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                self.client.post(page, {'team': self.team.pk, 'is_blocked': 'on', '_save': 'Save'})
        self.other_staff.refresh_from_db()
        self.assertFalse(self.other_staff.is_blocked)
        self.assertFalse(LogEntry.objects.exists())
