"""Team leads can find and block ordinary members of their own team."""
from django.test import TestCase
from django.urls import reverse

from tests.helpers import TeamSetup


class LeadMemberAccessTests(TeamSetup, TestCase):
    def setUp(self):
        self.client.force_login(self.lead)

    def test_team_detail_lists_members_with_membership_links(self):
        """Catches a team page hiding its roster or linking to the forbidden identity editor."""
        response = self.client.get(reverse('admin:teams_team_change', args=[self.support.pk]))
        self.assertContains(response, self.member.email)
        self.assertContains(response, reverse('admin:accounts_staffmembership_change', args=[self.member.pk]))
        self.assertNotContains(response, self.outsider.email)

    def test_lead_can_block_and_unblock_own_member_without_group_grants(self):
        """Catches requiring extra grants for managing an ordinary member of one's own team."""
        url = reverse('admin:accounts_staffmembership_change', args=[self.member.pk])
        self.assertContains(self.client.get(url), 'name="is_blocked"')
        for operation, expected in (('block', True), ('unblock', False)):
            response = self.client.post(reverse(
                f'admin:accounts_staffmembership_{operation}', args=[self.member.pk]))
            self.assertEqual(response.status_code, 302)
            self.member.refresh_from_db()
            self.assertEqual(self.member.is_blocked, expected)

    def test_role_alone_does_not_allow_blocking_outsiders_or_leads(self):
        """Catches the own-team allowance extending to other teams or protected roles."""
        for target in (self.outsider, self.available, self.lead, self.second_lead, self.admin):
            response = self.client.post(reverse('admin:accounts_staffmembership_block', args=[target.pk]))
            self.assertEqual(response.status_code, 403)
            target.refresh_from_db()
            self.assertFalse(target.is_blocked)

    def test_lead_can_save_member_blocked_status_in_membership_form(self):
        """Catches a working command endpoint leaving the visible form unable to save blocking."""
        response = self.client.post(reverse(
            'admin:accounts_staffmembership_change', args=[self.member.pk]), {
                'team': self.support.pk, 'is_blocked': 'on', '_save': 'Save',
            })
        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_blocked)
        self.assertEqual(self.member.team_id, self.support.pk)

    def test_inactive_team_revokes_lead_blocking_authority(self):
        """Catches the own-team allowance surviving team deactivation."""
        self.support.is_active = False
        self.support.save(update_fields=['is_active'])
        response = self.client.post(reverse(
            'admin:accounts_staffmembership_block', args=[self.member.pk]))
        self.assertEqual(response.status_code, 403)
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_blocked)
