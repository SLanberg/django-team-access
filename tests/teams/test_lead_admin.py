"""Team leads create staff and manage membership within their team."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from tests.helpers import PASSWORD, TeamSetup
from teams.models import Team


User = get_user_model()


class LeadAdminTests(TeamSetup, TestCase):
    def setUp(self):
        self.client.login(email='LEAD@example.com', password=PASSWORD)

    def test_lead_sees_all_staff_but_not_customers_or_administrators(self):
        """Catches hiding other teams or exposing customers and administrators in the staff directory."""
        response = self.client.get(reverse('admin:accounts_staffmembership_changelist'))
        self.assertEqual(response.status_code, 200)
        for email in ('member@example.com', 'available@example.com', 'second-lead@example.com', 'outsider@example.com'):
            self.assertContains(response, email)
        for email in ('customer@example.com', 'team-admin@example.com'):
            self.assertNotContains(response, email)

    def test_lead_can_assign_and_remove_staff_through_admin(self):
        """Catches a UI save reporting success without applying the requested membership."""
        url = reverse('admin:accounts_staffmembership_change', args=[self.available.pk])
        for destination, expected in ((str(self.support.pk), self.support), ('', None)):
            with self.subTest(destination=destination):
                response = self.client.post(url, {'team': destination, '_save': 'Save'})
                self.assertEqual(response.status_code, 302)
                self.available.refresh_from_db()
                self.assertEqual(self.available.team, expected)

    def test_forged_account_fields_cannot_escalate_or_rewrite_an_identity(self):
        """Catches hidden fields still being accepted by the server during membership edits."""
        response = self.client.post(reverse('admin:accounts_staffmembership_change', args=[self.available.pk]), {
            'team': self.support.pk, 'email': 'stolen@example.com',
            'first_name': 'Stolen', 'last_name': 'Identity', 'password': 'plaintext',
            'is_superuser': 'on', 'is_team_lead': 'on', 'is_blocked': 'on',
            'is_staff': '', 'is_active': '', 'groups': [self.group.pk],
            'user_permissions': [self.permission.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.available.refresh_from_db()
        self.assertEqual(self.available.team, self.support)
        self.assertEqual(self.available.email, 'available@example.com')
        self.assertEqual(self.available.get_full_name(), 'Alex Rivera')
        self.assertTrue(self.available.is_staff)
        self.assertTrue(self.available.is_active)
        self.assertTrue(self.available.is_blocked)
        self.assertFalse(self.available.is_superuser)
        self.assertFalse(self.available.is_team_lead)
        self.assertTrue(self.available.check_password(PASSWORD))
        self.assertFalse(self.available.groups.exists())
        self.assertFalse(self.available.user_permissions.exists())

    def test_forged_destination_cannot_transfer_an_own_member(self):
        """Catches accepting a team ID omitted from the lead's visible choices."""
        response = self.client.post(reverse('admin:accounts_staffmembership_change', args=[self.member.pk]), {
            'team': self.sales.pk, '_save': 'Save',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('team', response.context['adminform'].form.errors)
        self.member.refresh_from_db()
        self.assertEqual(self.member.team, self.support)

    def test_direct_posts_cannot_modify_outsiders_or_other_leads(self):
        """Catches protecting list visibility while leaving object URLs writable."""
        for target in (self.outsider, self.second_lead, self.admin, self.customer):
            with self.subTest(target=target.email):
                before = User.objects.filter(pk=target.pk).values().get()
                response = self.client.post(reverse('admin:accounts_staffmembership_change', args=[target.pk]), {
                    'team': '', 'email': 'stolen@example.com', '_save': 'Save',
                })
                self.assertIn(response.status_code, (302, 403, 404))
                self.assertEqual(User.objects.filter(pk=target.pk).values().get(), before)

    def test_lead_can_read_own_team_but_cannot_rename_it(self):
        """Catches a read-only team page accepting edits through a direct POST."""
        url = reverse('admin:teams_team_change', args=[self.support.pk])
        self.assertContains(self.client.get(url), 'Support')
        self.assertEqual(self.client.post(url, {'name': 'Renamed', '_save': 'Save'}).status_code, 403)
        self.support.refresh_from_db()
        self.assertEqual(self.support.name, 'Support')

    def test_lead_cannot_use_identity_editor_reset_passwords_or_manage_groups_and_teams(self):
        """Catches hiding admin links without enforcing restrictions on write requests."""
        for url, data in (
            (reverse('admin:accounts_user_add'), {'email': 'forged@example.com'}),
            (reverse('admin:auth_user_password_change', args=[self.member.pk]),
             {'password1': 'Changed-password-123!', 'password2': 'Changed-password-123!'}),
            (reverse('admin:auth_group_add'), {'name': 'Forged group'}),
            (reverse('admin:teams_team_add'), {'name': 'Forged team'}),
            (reverse('admin:accounts_user_delete', args=[self.member.pk]), {'post': 'yes'}),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, data).status_code, 403)
        self.member.refresh_from_db()
        self.assertTrue(self.member.check_password(PASSWORD))
        self.assertFalse(User.objects.filter(email='forged@example.com').exists())
        self.assertFalse(Group.objects.filter(name='Forged group').exists())
        self.assertFalse(Team.objects.filter(name='Forged team').exists())

    def test_all_group_permissions_still_cannot_grant_administrative_writes(self):
        """Catches Django permission grants overriding the project's administrative boundary."""
        self.group.permissions.set(Permission.objects.all())
        self.support.groups.add(self.group)
        for actor in (self.member, self.lead):
            with self.subTest(actor=actor.email):
                self.client.force_login(actor)
                for url in (reverse('admin:accounts_user_add'), reverse('admin:auth_group_add'),
                            reverse('admin:teams_team_add')):
                    self.assertEqual(self.client.post(url, {'name': 'Escalated'}).status_code, 403)
                response = self.client.get(reverse('admin:teams_team_changelist'))
                self.assertContains(response, 'Support')
                self.assertContains(response, 'Sales')
                response = self.client.post(reverse('admin:teams_team_change', args=[self.sales.pk]),
                                            {'name': 'Stolen', '_save': 'Save'})
                self.assertIn(response.status_code, (302, 403, 404))
        self.sales.refresh_from_db()
        self.assertEqual(self.sales.name, 'Sales')

    def test_lead_can_create_staff_in_own_team_with_audited_identity(self):
        """Catches missing creation, forged privilege/team fields, or missing actor history."""
        from auditlog.models import LogEntry
        url = reverse('admin:accounts_staffmembership_add')
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'name="password1"')
        response = self.client.post(url, {
            'email': 'new-staff@example.com', 'first_name': 'New', 'last_name': 'Staff',
            'password1': PASSWORD, 'password2': PASSWORD, '_save': 'Save',
            'team': self.sales.pk, 'is_superuser': 'on', 'is_team_lead': 'on',
            'is_blocked': 'on', 'groups': [self.group.pk],
            'user_permissions': [self.permission.pk],
        })
        self.assertEqual(response.status_code, 302)
        staff = User.objects.get(email='new-staff@example.com')
        self.assertEqual(staff.team, self.support)
        self.assertTrue(staff.is_staff)
        self.assertTrue(staff.is_active)
        self.assertTrue(staff.check_password(PASSWORD))
        self.assertFalse(staff.is_superuser)
        self.assertFalse(staff.is_team_lead)
        self.assertFalse(staff.is_blocked)
        self.assertFalse(staff.groups.exists())
        self.assertFalse(staff.user_permissions.exists())
        events = LogEntry.objects.filter(object_id=str(staff.pk), changes__object_type='accounts.user')
        self.assertCountEqual(events.values_list('action', flat=True), ['CREATE', 'ADD_MEMBER'])
        for event in events:
            self.assertEqual(event.actor_id, self.lead.pk)
            self.assertEqual(event.user_email, self.lead.email)
        self.assertEqual(events.get(action='ADD_MEMBER').changes['team_id'], self.support.pk)

    def test_non_leads_cannot_create_staff_even_with_permissions(self):
        """Catches ordinary staff or inactive-team leads gaining account creation."""
        self.group.permissions.set(Permission.objects.all())
        self.support.groups.add(self.group)
        for actor in (self.member, self.customer):
            self.client.force_login(actor)
            response = self.client.post(reverse('admin:accounts_staffmembership_add'), {})
            self.assertIn(response.status_code, (302, 403))
        self.support.is_active = False
        self.support.save()
        self.client.force_login(self.lead)
        response = self.client.post(reverse('admin:accounts_staffmembership_add'), {})
        self.assertIn(response.status_code, (302, 403))
