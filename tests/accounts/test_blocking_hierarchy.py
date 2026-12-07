"""Role hierarchy tested through the same back-office routes as the buttons."""
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.contrib.auth.models import Group, Permission
from django.test import Client, TestCase
from django.urls import reverse

from auditlog.models import LogEntry
from teams.models import Team
from accounts.models import User
from tests.helpers import PASSWORD, create_account


class BlockingHierarchyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.team = Team.objects.create(name='Blocking operators')
        cls.group = Group.objects.create(name='Blocking permissions')
        cls.team.groups.add(cls.group)
        cls.operator = create_account('operator@block.example', is_staff=True, team=cls.team)
        cls.lead = create_account('lead@block.example', is_staff=True, is_team_lead=True, team=cls.team)
        cls.root = create_account('root@block.example', is_staff=True, is_superuser=True)
        cls.customer = create_account('customer@block.example')
        cls.staff = create_account('staff@block.example', is_staff=True)
        other_team = Team.objects.create(name='Other team')
        cls.other_staff = create_account('other-staff@block.example', is_staff=True, team=other_team)
        cls.other_lead = create_account('other-lead@block.example', is_staff=True, is_team_lead=True, team=other_team)
        cls.other_root = create_account('other-root@block.example', is_staff=True, is_superuser=True)

    def grant(self, *codes):
        self.group.permissions.set(Permission.objects.filter(content_type__app_label='accounts', codename__in=codes))

    def url(self, target, operation, *, root=False):
        section = 'user' if root else 'staffmembership' if target.is_staff else 'customer'
        return reverse(f'admin:accounts_{section}_{operation}', args=[target.pk])

    def test_role_and_permission_matrix_for_block_and_unblock(self):
        """Catches staff escalation, peer-lead blocking, and missing grants."""
        for actor, allowed_targets in (
            (self.operator, {self.customer.pk}),
            (self.lead, {self.customer.pk, self.staff.pk}),
            (self.root, {self.customer.pk, self.staff.pk, self.other_lead.pk, self.other_root.pk}),
        ):
            self.client.force_login(actor)
            for operation in ('block', 'unblock'):
                for granted in (False, True):
                    self.grant(*([f'{operation}_customer', f'{operation}_staffmembership'] if granted else []))
                    for target in (self.customer, self.staff, self.other_lead, self.other_root):
                        with self.subTest(actor=actor.email, operation=operation, grant=granted, target=target.email):
                            User.objects.filter(pk=target.pk).update(is_blocked=operation == 'unblock')
                            LogEntry.objects.all().delete()
                            response = self.client.post(self.url(target, operation, root=actor.is_superuser))
                            allowed = target.pk in allowed_targets and (granted or actor.is_superuser)
                            self.assertEqual(response.status_code, 302 if allowed else 403)
                            target.refresh_from_db()
                            self.assertEqual(target.is_blocked, operation == 'block' if allowed else operation == 'unblock')
                            self.assertEqual(LogEntry.objects.count(), int(allowed))
                            if allowed:
                                entry = LogEntry.objects.get()
                                self.assertEqual(entry.action, operation.upper())
                                self.assertEqual(entry.object_id, str(target.pk))
                                self.assertEqual(entry.user_email, actor.email)

    def test_blocking_only_grant_allows_checkbox_save_without_other_edits(self):
        """Catches immediate changes, missing Save, and unauthorized team/identity edits."""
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
        self.grant('block_staffmembership')
        self.client.force_login(self.lead)
        page = reverse('admin:accounts_staffmembership_change', args=[self.other_staff.pk])
        with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                self.client.post(page, {'is_blocked': 'on', '_save': 'Save'})
        self.other_staff.refresh_from_db()
        self.assertFalse(self.other_staff.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_staff_and_superuser_commands_require_post_and_csrf(self):
        """Catches unsafe links and unprotected staff or superuser commands."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        for actor, target in ((self.lead, self.staff), (self.root, self.other_root)):
            self.client.force_login(actor)
            secure = Client(enforce_csrf_checks=True)
            secure.force_login(actor)
            for operation in ('block', 'unblock'):
                url = self.url(target, operation, root=actor.is_superuser)
                self.assertEqual(self.client.get(url).status_code, 405)
                self.assertEqual(secure.post(url).status_code, 403)
        self.assertFalse(LogEntry.objects.exists())

    def test_staff_audit_failure_rolls_back_both_transitions(self):
        """Catches blocking staff outside the transaction used for auditing."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        self.client.force_login(self.lead)
        for operation in ('block', 'unblock'):
            User.objects.filter(pk=self.staff.pk).update(is_blocked=operation == 'unblock')
            with patch('accounts.admin.record', side_effect=RuntimeError('audit unavailable')):
                with self.assertRaisesMessage(RuntimeError, 'audit unavailable'):
                    self.client.post(self.url(self.staff, operation))
            self.staff.refresh_from_db()
            self.assertEqual(self.staff.is_blocked, operation == 'unblock')
        self.assertFalse(LogEntry.objects.exists())

    def test_blocking_staff_or_superuser_revokes_login_and_existing_session(self):
        """Catches superuser authentication bypassing blocked status."""
        self.client.force_login(self.root)
        for target in (self.staff, self.other_root):
            existing_session = Client()
            self.assertTrue(existing_session.login(email=target.email, password=PASSWORD))
            self.assertEqual(self.client.post(self.url(target, 'block', root=True)).status_code, 302)
            self.assertIsNone(authenticate(email=target.email, password=PASSWORD))
            self.assertFalse(existing_session.get('/admin/').wsgi_request.user.is_authenticated)
            self.assertEqual(self.client.post(self.url(target, 'unblock', root=True)).status_code, 302)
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
                    self.assertNotContains(response, self.url(target, operation))
                    self.assertEqual(self.client.post(self.url(target, operation)).status_code, 403)
                target.refresh_from_db()
                self.assertEqual(target.is_blocked, blocked)
                self.assertFalse(LogEntry.objects.filter(
                    object_id=str(target.pk), action__in=['BLOCK', 'UNBLOCK'],
                ).exists())
