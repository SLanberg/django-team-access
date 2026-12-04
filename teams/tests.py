from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Team
from .services import set_membership

User = get_user_model()


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TeamTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.team = Team.objects.create(name='Support')
        cls.other_team = Team.objects.create(name='Sales')
        cls.admin = User.objects.create_superuser('admin@example.com', 'test-password', name='Admin')
        cls.lead = User.objects.create_user('lead@example.com', name='Lead', is_staff=True,
                                           team=cls.team, is_team_lead=True)
        cls.member = User.objects.create_user('member@example.com', name='Member',
                                             is_staff=True, team=cls.team)
        cls.other = User.objects.create_user('other@example.com', name='Other',
                                            is_staff=True, team=cls.other_team)
        cls.unassigned = User.objects.create_user('new@example.com', name='New', is_staff=True)
        cls.customer = User.objects.create_user('customer@example.com', name='Customer')
        cls.group = Group.objects.create(name='Team permissions')
        cls.permission = Permission.objects.get(content_type__app_label='teams', codename='view_team')
        cls.group.permissions.add(cls.permission)

    def test_team_groups_grant_permissions_and_revocation_is_immediate(self):
        self.assertFalse(self.member.has_perm('teams.view_team'))
        self.team.groups.add(self.group)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.assertTrue(async_to_sync(self.member.ahas_perm)('teams.view_team'))
        self.assertFalse(self.other.has_perm('teams.view_team'))
        self.team.groups.clear()
        self.assertFalse(self.member.has_perm('teams.view_team'))

    def test_direct_user_groups_and_permissions_do_not_bypass_team_policy(self):
        for user in (self.customer, self.member):
            user.groups.add(self.group)
            user.user_permissions.add(self.permission)
            self.assertFalse(user.has_perm('teams.view_team'))

    def test_with_perm_returns_team_members_and_superusers(self):
        self.team.groups.add(self.group)
        self.customer.groups.add(self.group)
        self.assertSetEqual(set(User.objects.with_perm('teams.view_team')),
                            {self.member, self.lead, self.admin})
        self.assertSetEqual(set(User.objects.with_perm(self.permission, include_superusers=False)),
                            {self.member, self.lead})

    def test_lead_can_add_unassigned_staff_and_remove_own_member(self):
        set_membership(actor=self.lead, user=self.unassigned, team=self.team)
        self.unassigned.refresh_from_db()
        self.assertEqual(self.unassigned.team, self.team)
        set_membership(actor=self.lead, user=self.member, team=None)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.team)
        self.assertTrue(self.member.is_staff)

    def test_lead_cannot_take_other_members_or_change_leads_superusers_and_customers(self):
        for target, team in (
            (self.other, self.team), (self.member, self.other_team),
            (self.lead, None), (self.admin, self.team), (self.customer, self.team),
        ):
            with self.subTest(target=target.email, team=team), self.assertRaises(PermissionDenied):
                set_membership(actor=self.lead, user=target, team=team)

    def test_ordinary_inactive_and_anonymous_users_cannot_manage_members(self):
        for actor in (self.member, self.customer, AnonymousUser()):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                set_membership(actor=actor, user=self.unassigned, team=self.team)
        self.lead.is_active = False
        self.lead.save(update_fields=['is_active'])
        with self.assertRaises(PermissionDenied):
            set_membership(actor=self.lead, user=self.unassigned, team=self.team)

    def test_superuser_can_move_members_between_teams(self):
        set_membership(actor=self.admin, user=self.other, team=self.team)
        self.other.refresh_from_db()
        self.assertEqual(self.other.team, self.team)

    def test_superuser_can_create_team_with_groups_and_assign_a_lead_in_admin(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin:teams_team_add'), {
            'name': 'Operations', 'groups': [self.group.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        team = Team.objects.get(name='Operations')
        self.assertEqual(list(team.groups.all()), [self.group])
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.unassigned.pk]), {
            'email': self.unassigned.email, 'name': self.unassigned.name,
            'is_active': 'on', 'is_staff': 'on', 'team': team.pk,
            'is_team_lead': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.unassigned.refresh_from_db()
        self.assertEqual(self.unassigned.team, team)
        self.assertTrue(self.unassigned.is_team_lead)

    def test_lead_can_login_by_email_and_view_own_team_read_only(self):
        self.lead.set_password('test-password')
        self.lead.save(update_fields=['password'])
        response = self.client.post(reverse('admin:login'), {
            'username': self.lead.email.upper(), 'password': 'test-password',
            'next': reverse('admin:index'),
        })
        self.assertRedirects(response, reverse('admin:index'))
        url = reverse('admin:teams_team_change', args=[self.team.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'name': 'Changed', '_save': 'Save'}).status_code, 403)
        self.team.refresh_from_db()
        self.assertEqual(self.team.name, 'Support')

    def test_lead_admin_list_and_forms_are_scoped(self):
        self.client.force_login(self.lead)
        response = self.client.get(reverse('admin:accounts_user_changelist'))
        self.assertContains(response, self.member.email)
        self.assertContains(response, self.unassigned.email)
        self.assertNotContains(response, self.other.email)
        self.assertNotContains(response, self.customer.email)
        self.assertEqual(self.client.get(reverse('admin:accounts_user_change', args=[self.other.pk])).status_code, 302)
        response = self.client.get(reverse('admin:accounts_user_change', args=[self.member.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="is_superuser"')
        self.assertNotContains(response, 'name="password"')

    def test_lead_admin_membership_change_ignores_forged_privilege_fields(self):
        self.client.force_login(self.lead)
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.unassigned.pk]), {
            'team': self.team.pk, 'is_superuser': 'on', 'is_team_lead': 'on',
            'email': 'hijacked@example.com', 'password': 'plain-text', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.unassigned.refresh_from_db()
        self.assertEqual(self.unassigned.team, self.team)
        self.assertEqual(self.unassigned.email, 'new@example.com')
        self.assertFalse(self.unassigned.is_superuser)
        self.assertFalse(self.unassigned.is_team_lead)
        self.assertFalse(self.unassigned.has_usable_password())
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.unassigned.pk]), {
            'team': '', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.unassigned.refresh_from_db()
        self.assertIsNone(self.unassigned.team)

    def test_lead_cannot_assign_other_team_through_admin(self):
        self.client.force_login(self.lead)
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.member.pk]), {
            'team': self.other_team.pk, '_save': 'Save',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['adminform'].form, 'team',
                             'Select a valid choice. That choice is not one of the available choices.')
        self.member.refresh_from_db()
        self.assertEqual(self.member.team, self.team)

    def test_lead_cannot_change_passwords_create_users_or_manage_groups(self):
        self.client.force_login(self.lead)
        urls = (
            reverse('admin:auth_user_password_change', args=[self.member.pk]),
            reverse('admin:accounts_user_add'),
            reverse('admin:auth_group_changelist'),
            reverse('admin:teams_team_add'),
        )
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_group_grants_cannot_escalate_account_or_team_administration(self):
        self.group.permissions.set(Permission.objects.all())
        self.team.groups.add(self.group)
        self.client.force_login(self.member)
        for url in (
            reverse('admin:accounts_user_changelist'), reverse('admin:auth_group_changelist'),
            reverse('admin:teams_team_add'),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        response = self.client.get(reverse('admin:teams_team_changelist'))
        self.assertContains(response, self.team.name)
        self.assertNotContains(response, self.other_team.name)
