"""Directory visibility is broader than membership editing authority."""
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from tests.helpers import TeamSetup


class StaffDirectoryTests(TeamSetup, TestCase):
    def test_staff_and_leads_can_browse_all_teams_and_staff_without_grants(self):
        """Catches limiting directory reads to one's own team or requiring editing grants."""
        for actor in (self.lead, self.member, self.available):
            with self.subTest(actor=actor.email):
                self.client.force_login(actor)
                teams = self.client.get(reverse('admin:teams_team_changelist'))
                self.assertContains(teams, self.support.name)
                self.assertContains(teams, self.sales.name)
                staff = self.client.get(reverse('admin:accounts_staffmembership_changelist'))
                for target in (self.member, self.outsider, self.available):
                    self.assertContains(staff, target.email)
                self.assertNotContains(staff, self.customer.email)
                self.assertNotContains(staff, self.admin.email)
                self.assertEqual(self.client.get(reverse(
                    'admin:accounts_staffmembership_change', args=[self.outsider.pk])).status_code, 200)

    def test_my_team_and_all_staff_links_switch_the_roster(self):
        """Catches missing navigation or a My Team view that includes outsiders/unassigned staff."""
        self.client.force_login(self.lead)
        url = reverse('admin:accounts_staffmembership_changelist')
        response = self.client.get(url, {'scope': 'mine'})
        self.assertContains(response, 'My Team')
        self.assertContains(response, 'All Staff')
        self.assertContains(response, self.member.email)
        self.assertNotContains(response, self.outsider.email)
        self.assertNotContains(response, self.available.email)
        self.assertContains(self.client.get(url), self.outsider.email)

    def test_lead_cannot_block_other_staff_even_with_all_group_permissions(self):
        """Catches group grants overriding team ownership on direct commands and forms."""
        self.group.permissions.set(Permission.objects.all())
        self.support.groups.add(self.group)
        self.client.force_login(self.lead)
        for target, expected_team, expected_status in (
            (self.outsider, self.sales.pk, 403),
            (self.available, self.support.pk, 302),
            (self.second_lead, self.support.pk, 403),
        ):
            with self.subTest(target=target.email):
                url = reverse('admin:accounts_staffmembership_change', args=[target.pk])
                page = self.client.get(url)
                self.assertNotIn('is_blocked', page.context['adminform'].form.fields)
                for operation in ('block', 'unblock'):
                    response = self.client.post(reverse(
                        f'admin:accounts_staffmembership_{operation}', args=[target.pk]))
                    self.assertEqual(response.status_code, 403)
                self.assertEqual(self.client.post(url, {
                    'team': self.support.pk, 'is_blocked': 'on', '_save': 'Save',
                }).status_code, expected_status)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
                self.assertEqual(target.team_id, expected_team)

    def test_ordinary_staff_directory_access_does_not_allow_membership_or_blocking_changes(self):
        """Catches read access accidentally giving ordinary staff the lead's management powers."""
        self.group.permissions.set(Permission.objects.all())
        self.support.groups.add(self.group)
        self.client.force_login(self.member)
        response = self.client.post(reverse(
            'admin:accounts_staffmembership_change', args=[self.available.pk]), {
                'team': self.support.pk, '_save': 'Save',
            })
        self.assertEqual(response.status_code, 403)
        self.available.refresh_from_db()
        self.assertIsNone(self.available.team_id)
        response = self.client.post(reverse(
            'admin:accounts_staffmembership_block', args=[self.second_lead.pk]))
        self.assertEqual(response.status_code, 403)
        self.second_lead.refresh_from_db()
        self.assertFalse(self.second_lead.is_blocked)
