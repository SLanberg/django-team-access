"""Blocking commands enforce request safety, atomic auditing, and session revocation."""
from unittest.mock import patch
from django.contrib.auth import authenticate
from django.test import Client, TestCase
from django.urls import reverse
from auditlog.models import LogEntry
from accounts.models import User
from tests.helpers import PASSWORD, create_account, BlockingSetup


class BlockingCommandTests(BlockingSetup, TestCase):
    def test_staff_and_superuser_commands_require_post_and_csrf(self):
        """Catches unsafe links and unprotected staff or superuser commands."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        for actor, target, section in (
            (self.lead, self.staff, 'staffmembership'),
            (self.root, self.other_root, 'user'),
        ):
            self.client.force_login(actor)
            secure = Client(enforce_csrf_checks=True)
            secure.force_login(actor)
            for operation in ('block', 'unblock'):
                url = self.url(target, operation, section=section)
                self.assertEqual(self.client.get(url).status_code, 405)
                self.assertEqual(secure.post(url).status_code, 403)
        self.assertFalse(LogEntry.objects.exists())

    def test_staff_audit_failure_rolls_back_both_transitions(self):
        """Catches blocking staff outside the transaction used for auditing."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        User.objects.filter(pk=self.staff.pk).update(team=self.team)
        self.client.force_login(self.lead)
        for operation, initially_blocked in (('block', False), ('unblock', True)):
            User.objects.filter(pk=self.staff.pk).update(is_blocked=initially_blocked)
            with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
                with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                    self.client.post(self.url(self.staff, operation, section='staffmembership'))
            self.staff.refresh_from_db()
            self.assertEqual(self.staff.is_blocked, initially_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_blocking_staff_or_superuser_revokes_login_and_existing_session(self):
        """Catches superuser authentication bypassing blocked status."""
        self.client.force_login(self.root)
        for target in (self.staff, self.other_root):
            existing_session = Client()
            self.assertTrue(existing_session.login(email=target.email, password=PASSWORD))
            self.assertEqual(self.client.post(self.url(target, 'block', section='user')).status_code, 302)
            self.assertIsNone(authenticate(email=target.email, password=PASSWORD))
            self.assertFalse(existing_session.get('/admin/').wsgi_request.user.is_authenticated)
            self.assertEqual(self.client.post(self.url(target, 'unblock', section='user')).status_code, 302)
            self.assertIsNotNone(authenticate(email=target.email, password=PASSWORD))

    def test_leads_cannot_block_or_unblock_peer_leads_in_any_team(self):
        """Catches hiding buttons while forged POSTs still change peer lead accounts."""
        peer = create_account('peer@block.example', is_staff=True, is_team_lead=True, team=self.team)
        self.grant('block_staffmembership', 'unblock_staffmembership')
        self.client.force_login(self.lead)
        for target in (peer, self.other_lead):
            for blocked in (False, True):
                User.objects.filter(pk=target.pk).update(is_blocked=blocked)
                page = reverse('admin:accounts_staffmembership_change', args=[target.pk])
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                for operation in ('block', 'unblock'):
                    self.assertNotContains(response, self.url(target, operation, section='staffmembership'))
                    self.assertEqual(self.client.post(self.url(target, operation, section='staffmembership')).status_code, 403)
                target.refresh_from_db()
                self.assertEqual(target.is_blocked, blocked)
                self.assertFalse(LogEntry.objects.filter(
                    object_id=str(target.pk), action__in=['BLOCK', 'UNBLOCK'],
                ).exists())
