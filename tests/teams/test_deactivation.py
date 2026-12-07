"""Suspending a team revokes access while preserving membership."""
from django.contrib.auth import get_user_model
from asgiref.sync import async_to_sync
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse
from teams.models import Team
from teams.services import set_membership
from tests.helpers import TeamSetup


User = get_user_model()


class TeamDeactivationTests(TeamSetup, TestCase):
    def test_deactivation_revokes_permissions_immediately_and_reactivation_restores_them(self):
        """Catches cached grants and permission lookups ignoring team activation."""
        self.support.groups.add(self.group)
        self.sales.groups.add(self.group)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        from teams.audit import record
        entry = record(self.lead, self.member, 'VIEW')
        Team.objects.filter(pk=self.support.pk).update(is_active=False)
        entry.refresh_from_db()
        self.assertEqual(entry.team_name, 'Support')
        self.assertFalse(self.member.has_perm('teams.view_team'))
        self.assertFalse(async_to_sync(self.member.ahas_perm)('teams.view_team'))
        self.assertFalse(self.member.has_module_perms('teams'))
        self.assertNotIn(self.member, User.objects.with_perm('teams.view_team'))
        self.assertTrue(self.outsider.has_perm('teams.view_team'))
        self.assertTrue(self.admin.has_perm('teams.view_team'))
        Team.objects.filter(pk=self.support.pk).update(is_active=True)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.assertTrue(async_to_sync(self.member.ahas_perm)('teams.view_team'))
        self.assertIn(self.member, User.objects.with_perm('teams.view_team'))

    def test_deactivated_team_lead_cannot_manage_members_with_loaded_identity(self):
        """Catches lead privileges bypassing revocation through the service."""
        self.assertTrue(self.lead.team.is_active)
        Team.objects.filter(pk=self.support.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            set_membership(actor=self.lead, user=self.available, team=self.support)
        self.available.refresh_from_db()
        self.assertIsNone(self.available.team_id)

    def test_existing_sessions_lose_team_and_membership_pages_after_deactivation(self):
        """Catches admin role shortcuts preserving access after deactivation."""
        self.support.groups.add(self.group)
        for actor in (self.lead, self.member):
            with self.subTest(actor=actor.email):
                Team.objects.filter(pk=self.support.pk).update(is_active=True)
                self.client.force_login(actor)
                team_url = reverse('admin:teams_team_change', args=[self.support.pk])
                self.assertEqual(self.client.get(team_url).status_code, 200)
                Team.objects.filter(pk=self.support.pk).update(is_active=False)
                self.assertEqual(self.client.get(team_url).status_code, 403)
                self.assertEqual(self.client.get(reverse('admin:accounts_staffmembership_changelist')).status_code, 403)
                response = self.client.post(
                    reverse('admin:accounts_staffmembership_change', args=[self.available.pk]),
                    {'team': self.support.pk, '_save': 'Save'},
                )
                self.assertEqual(response.status_code, 403)
        self.available.refresh_from_db()
        self.assertIsNone(self.available.team_id)
