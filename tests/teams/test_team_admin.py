"""Team administration is reserved for superusers."""
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from tests.helpers import PASSWORD, TeamSetup
from teams.models import Team


class SuperuserTeamAdminTests(TeamSetup, TestCase):
    def test_direct_permissions_are_absent_and_forged_grants_are_ignored(self):
        """Catches hidden direct-grant fields remaining writable by crafted requests."""
        self.client.force_login(self.admin)
        url = reverse('admin:accounts_user_change', args=[self.member.pk])
        response = self.client.get(url)
        self.assertNotIn('user_permissions', response.context['adminform'].form.fields)
        self.assertNotIn('groups', response.context['adminform'].form.fields)
        response = self.client.post(url, {
            'email': self.member.email, 'first_name': 'Alex', 'last_name': 'Rivera',
            'is_staff': 'on', 'is_active': 'on', 'team': self.support.pk,
            'user_permissions': [self.permission.pk], 'groups': [self.group.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.member.user_permissions.exists())
        self.assertFalse(self.member.groups.exists())
        self.assertFalse(self.member.has_perm('teams.view_team'))

    def test_leads_and_members_with_change_permission_cannot_edit_team_descriptions(self):
        """Catches granted change permissions allowing forged edits through a viewable page."""
        self.support.description = 'Original support description.'
        self.support.save(update_fields=['description'])
        self.group.permissions.set(Permission.objects.all())
        self.support.groups.add(self.group)
        url = reverse('admin:teams_team_change', args=[self.support.pk])

        for actor in (self.lead, self.member):
            with self.subTest(actor=actor.email):
                self.client.force_login(actor)
                self.assertTrue(actor.has_perm('teams.change_team'))
                self.assertContains(self.client.get(url), 'Original support description.')
                response = self.client.post(url, {
                    'name': self.support.name,
                    'description': 'Unauthorized replacement.',
                    'groups': [self.group.pk],
                    '_save': 'Save',
                })
                self.assertEqual(response.status_code, 403)
                self.support.refresh_from_db()
                self.assertEqual(self.support.description, 'Original support description.')

    def test_superuser_can_create_and_edit_a_team_with_a_description(self):
        """Catches a missing description input or saves silently discarding its value."""
        self.client.force_login(self.admin)
        url = reverse('admin:teams_team_add')
        self.assertContains(self.client.get(url), 'name="description"')
        response = self.client.post(url, {
            'name': 'Customer success', 'description': 'Help customers.\nResolve requests.',
            '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        team = Team.objects.get(name='Customer success')
        self.assertEqual(team.description, 'Help customers.\nResolve requests.')
        response = self.client.post(reverse('admin:teams_team_change', args=[team.pk]), {
            'name': 'Customer support', 'description': 'Handle support requests.', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        team.refresh_from_db()
        self.assertEqual(team.name, 'Customer support')
        self.assertEqual(team.description, 'Handle support requests.')

    def test_non_superusers_cannot_create_teams_even_with_group_permissions(self):
        """Catches permission grants or forged POSTs bypassing superuser-only creation."""
        self.group.permissions.set(Permission.objects.all())
        self.support.groups.add(self.group)
        for actor, expected_status in (
            (self.lead, 403),
            (self.member, 403),
            (self.available, 403),
            (self.customer, 302),
            (None, 302),
        ):
            with self.subTest(actor=str(actor)):
                self.client.logout()
                if actor is not None:
                    self.client.force_login(actor)
                url = reverse('admin:teams_team_add')
                for response in (
                    self.client.get(url),
                    self.client.post(url, {
                        'name': 'Unauthorized team', 'description': 'Forged description',
                        '_save': 'Save',
                    }),
                ):
                    self.assertEqual(response.status_code, expected_status)
                self.assertFalse(Team.objects.filter(name='Unauthorized team').exists())

    def test_admin_can_create_a_team_assign_groups_and_promote_a_lead(self):
        """Catches losing group assignments or failing to persist lead promotion in Admin."""
        self.client.login(email=self.admin.email, password=PASSWORD)
        response = self.client.post(reverse('admin:teams_team_add'), {
            'name': 'Operations', 'is_active': 'on', 'groups': [self.group.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        team = Team.objects.get(name='Operations')
        self.assertEqual(list(team.groups.all()), [self.group])
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.available.pk]), {
            'email': 'available@example.com', 'first_name': 'Alex', 'last_name': 'Rivera',
            'team': team.pk, 'is_team_lead': 'on', 'is_staff': 'on', 'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.available.refresh_from_db()
        self.assertEqual(self.available.team, team)
        self.assertTrue(self.available.is_team_lead)
        self.assertTrue(self.available.has_perm('teams.view_team'))
