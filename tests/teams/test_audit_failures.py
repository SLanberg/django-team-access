"""Failed, denied, rolled-back, and automated changes do not claim success."""
from unittest.mock import patch
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from teams.models import Team
from teams.services import set_membership
from tests.helpers import AuditAdminSetup


class FailedActionHistoryTests(AuditAdminSetup, TestCase):
    def test_failed_profile_render_does_not_record_a_successful_view(self):
        """Catches logging a VIEW before the profile actually renders successfully."""
        with patch('django.template.response.TemplateResponse.render',
                   side_effect=RuntimeError('Cannot render profile')):
            with self.assertRaises(RuntimeError):
                self.client.get(reverse('admin:accounts_user_change', args=[self.member.pk]))
        self.assertEqual(self.events(), [])

    def test_failed_list_render_does_not_record_a_successful_list_view(self):
        """Catches list success being recorded before the page can render."""
        with patch('django.template.response.TemplateResponse.render',
                   side_effect=RuntimeError('Cannot render list')):
            with self.assertRaises(RuntimeError):
                self.client.get(reverse('admin:accounts_user_changelist'))
        self.assertEqual(self.events(), [])

    def test_list_audit_failure_does_not_return_an_unrecorded_success(self):
        """Catches swallowing audit storage failures and serving an unrecorded list."""
        with patch('teams.audit.LogEntry.objects.create',
                   side_effect=RuntimeError('Cannot store list event')):
            with self.assertRaises(RuntimeError):
                self.client.get(reverse('admin:accounts_user_changelist'))
        self.assertEqual(self.events(), [])

    def test_failed_or_denied_requests_do_not_log(self):
        """Catches attempted edits and unsuccessful reads being mistaken for completed actions."""
        self.assertEqual(self.save_team(name='').status_code, 200)
        self.assertEqual(self.save_staff_profile(email='bad-email').status_code, 200)
        self.client.force_login(self.lead)
        self.assertEqual(self.client.post(reverse('admin:teams_team_add'), {'name': 'Denied'}).status_code, 403)
        # The scoped queryset conceals this account and redirects instead of exposing it.
        self.assertEqual(self.client.get(reverse('admin:accounts_staffmembership_change', args=[self.admin.pk])).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('admin:accounts_user_change', args=[self.member.pk])).status_code, 302)
        self.assertEqual(self.events(), [])

    def test_membership_command_is_atomic_and_rejects_denied_operations(self):
        """Catches logs surviving rollback and logging before authorization succeeds."""
        with self.assertRaises(PermissionDenied):
            set_membership(actor=self.member, user=self.lead, team=None)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                set_membership(actor=self.admin, user=self.member, team=self.team)
                raise RuntimeError('Abort operation')
        self.member.refresh_from_db()
        self.assertIsNone(self.member.team_id)
        self.assertEqual(self.events(), [])
        set_membership(actor=self.admin, user=self.member, team=self.team)
        set_membership(actor=self.admin, user=self.member, team=self.team)
        self.assertEqual(self.events(), ['ADD_MEMBER'])

    def test_audit_failure_rolls_back_team_and_group_changes(self):
        """Catches business data committing when its required audit entry fails."""
        with patch('teams.admin.record', side_effect=RuntimeError('Storage failed')):
            with self.assertRaises(RuntimeError):
                self.save_team(name='Must roll back', groups=[self.group.pk])
        self.team.refresh_from_db()
        self.assertEqual(self.team.name, 'Support')
        self.assertFalse(self.team.groups.exists())
        self.assertEqual(self.events(), [])

    def test_direct_model_changes_are_not_automatically_logged(self):
        """Catches signals logging migrations, fixtures, and automated model operations."""
        team = Team.objects.create(name='Automated team')
        self.member.team = team
        self.member.save()
        team.groups.add(self.group)
        self.assertEqual(self.events(), [])

    def test_failed_single_deletion_keeps_group_and_records_no_success(self):
        """Catches a failed object deletion being recorded as completed."""
        url = reverse('admin:auth_group_delete', args=[self.group.pk])

        with patch.object(Group, 'delete', side_effect=RuntimeError('Deletion failed')):
            with self.assertRaisesMessage(RuntimeError, 'Deletion failed'):
                self.client.post(url, {'post': 'yes'})

        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())
        self.assertEqual(self.events(), [])

    def test_failed_bulk_deletion_restores_groups_and_records_no_success(self):
        """Catches rows or audit events committing before bulk deletion fails."""
        from django.db.models import QuerySet
        original_delete = QuerySet.delete

        def delete_then_fail(queryset):
            original_delete(queryset)
            raise RuntimeError('Deletion failed')

        with patch.object(QuerySet, 'delete', delete_then_fail):
            with self.assertRaisesMessage(RuntimeError, 'Deletion failed'):
                self.client.post(reverse('admin:auth_group_changelist'), {
                    'post': 'yes', 'action': 'delete_selected',
                    '_selected_action': [self.group.pk],
                })

        self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())
        self.assertEqual(self.events(), [])

    def test_protected_deletion_missing_detail_and_invalid_group_edits_do_not_log(self):
        """Catches recording confirmations, protected deletes, redirects, or validation errors."""
        self.member.team = self.team
        self.member.save()
        response = self.client.post(reverse('admin:teams_team_delete', args=[self.team.pk]), {'post': 'yes'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Team.objects.filter(pk=self.team.pk).exists())
        self.assertEqual(self.client.get(reverse('admin:auth_group_change', args=[999999])).status_code, 302)
        self.assertEqual(self.client.post(reverse('admin:auth_group_change', args=[self.group.pk]),
                                         {'name': '', '_save': 'Save'}).status_code, 200)
        self.assertEqual(self.events(), [])
