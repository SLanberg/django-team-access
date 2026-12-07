"""Team movements observed through authorized admin pages and membership commands."""
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.db import connection, transaction
from django.test import TestCase
from django.urls import reverse

from auditlog.models import LogEntry
from teams.models import Team
from teams.services import set_membership
from accounts.models import TeamMembershipHistory
from tests.helpers import create_account


class TeamHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = create_account('history-test-admin@example.com', is_staff=True, is_superuser=True)
        cls.sales = Team.objects.create(name='Sales')
        cls.support = Team.objects.create(name='Support')
        cls.member = create_account('member@example.com', is_staff=True, team=cls.sales)
        cls.lead = create_account('lead@example.com', is_staff=True, team=cls.support, is_team_lead=True)

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse('admin:accounts_user_change', args=[self.member.pk])

    def save_profile(self, **overrides):
        self.member.refresh_from_db()
        data = dict(email=self.member.email, first_name=self.member.first_name,
                    last_name=self.member.last_name, is_staff='on', is_active='on',
                    team=self.member.team_id or '',
                    is_team_lead='on' if self.member.is_team_lead else '', _save='Save')
        data.update(overrides)
        self.assertEqual(self.client.post(self.url, data).status_code, 302)

    def test_transfer_and_lead_change_show_one_complete_result_per_save(self):
        """Catches duplicate transfer rows, missing lead-only changes, and no-op entries."""
        self.save_profile(team=self.support.pk, is_team_lead='on')
        self.save_profile(is_team_lead='')
        self.save_profile()
        rows = list(TeamMembershipHistory.objects.filter(user_id=self.member.pk))
        self.assertEqual([(r.team_id, r.team_name, r.is_lead, r.kind) for r in rows], [
            (self.support.pk, 'Support', False, 'change'),
            (self.support.pk, 'Support', True, 'change'),
            (self.sales.pk, 'Sales', False, 'baseline'),
        ])
        response = self.client.get(self.url)
        self.assertContains(response, '<summary>Team history</summary>', html=True)
        self.assertContains(response, 'Support (ID')
        self.assertContains(response, 'Sales (ID')
        self.assertContains(response, self.member.email)

    def test_history_preserves_names_and_ids_after_rename_and_deletion(self):
        """Catches historical rows resolving names from the current team or actor."""
        self.save_profile(team=self.support.pk)
        set_membership(actor=self.admin, user=self.member, team=None)
        team_id = self.support.pk
        self.support.name = 'Renamed'
        self.support.save()
        self.lead.team = None
        self.lead.is_team_lead = False
        self.lead.save()
        self.support.delete()
        response = self.client.get(self.url)
        self.assertContains(response, f'Support (ID {team_id})')
        self.assertContains(response, 'No team')
        row = TeamMembershipHistory.objects.filter(user_id=self.member.pk).first()
        self.assertIsNone(row.team_id)
        self.assertFalse(row.is_lead)

    def test_lead_can_expand_history_for_staff_across_teams(self):
        """Catches restricting directory history to the lead's own team or allowing anonymous access."""
        self.save_profile(team=self.support.pk)
        self.client.force_login(self.lead)
        self.url = reverse('admin:accounts_staffmembership_change', args=[self.member.pk])
        self.assertContains(self.client.get(self.url), '<summary>Team history</summary>', html=True)
        outsider = create_account('outsider@example.com', is_staff=True, team=self.sales)
        response = self.client.get(reverse('admin:accounts_staffmembership_change', args=[outsider.pk]))
        self.assertContains(response, '<summary>Team history</summary>', html=True)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_failed_membership_operation_does_not_leave_history(self):
        """Catches snapshots committing separately from the membership transaction."""
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                set_membership(actor=self.admin, user=self.member, team=self.support)
                raise RuntimeError('Abort')
        self.assertFalse(TeamMembershipHistory.objects.filter(user_id=self.member.pk).exists())
        with patch('accounts.team_history.snapshot_membership', side_effect=RuntimeError('Storage failed')):
            with self.assertRaises(RuntimeError):
                set_membership(actor=self.admin, user=self.member, team=self.support)
        self.member.refresh_from_db()
        self.assertEqual(self.member.team_id, self.sales.pk)

    def test_backfill_preserves_known_facts_and_labels_unknown_details(self):
        """Catches inventing old team names/lead status from current membership."""
        event = LogEntry.objects.create(
            user_email=self.admin.email, team_name='Actor team', action='ADD_MEMBER',
            object_id=str(self.member.pk), object_repr='old-email@example.com',
            changes={'object_type': 'accounts.user', 'team_id': self.sales.pk},
        )
        import_module('accounts.migrations.0009_backfill_team_history').backfill(
            apps, SimpleNamespace(connection=connection),
        )
        rows = list(TeamMembershipHistory.objects.filter(user_id=self.member.pk))
        self.assertEqual(rows[0].kind, 'baseline')
        self.assertEqual(rows[0].team_name, 'Sales')
        self.assertEqual(rows[1].kind, 'legacy')
        self.assertEqual(rows[1].team_id, self.sales.pk)
        self.assertIsNone(rows[1].team_name)
        self.assertIsNone(rows[1].is_lead)
        self.assertEqual(rows[1].created_at, event.created_at)
        self.assertEqual(rows[1].user_label, 'old-email@example.com')
        response = self.client.get(self.url)
        self.assertContains(response, 'Unknown historical name')
        self.assertContains(response, 'Unknown')
