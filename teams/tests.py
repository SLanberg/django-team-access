"""Provisional team scenarios; the README contracts still need user confirmation."""
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.core.exceptions import PermissionDenied
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse

from accounts.testing import PASSWORD, create_account
from .models import Team
from .services import set_membership

User = get_user_model()


class TeamScenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.support = Team.objects.create(name='Support')
        cls.sales = Team.objects.create(name='Sales')
        cls.admin = User.objects.create_superuser(
            'admin@example.com', PASSWORD, first_name='Sam', last_name='Lee',
        )
        cls.lead = create_account('lead@example.com', is_staff=True, team=cls.support, is_team_lead=True)
        cls.second_lead = create_account('second-lead@example.com', is_staff=True, team=cls.support, is_team_lead=True)
        cls.member = create_account('member@example.com', is_staff=True, team=cls.support)
        cls.outsider = create_account('outsider@example.com', is_staff=True, team=cls.sales)
        cls.available = create_account('available@example.com', is_staff=True)
        cls.customer = create_account('customer@example.com')
        cls.group = Group.objects.create(name='Team readers')
        cls.permission = Permission.objects.get(content_type__app_label='teams', codename='view_team')
        cls.group.permissions.add(cls.permission)


class TeamPermissionTests(TeamScenario):
    def test_team_grant_and_revocation_change_permission_checks_immediately(self):
        """Catches stale permission caches and leaking a grant into another team."""
        self.assertFalse(self.member.has_perm('teams.view_team'))
        self.support.groups.add(self.group)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.assertTrue(async_to_sync(self.member.ahas_perm)('teams.view_team'))
        self.assertFalse(self.outsider.has_perm('teams.view_team'))
        self.support.groups.remove(self.group)
        self.assertFalse(self.member.has_perm('teams.view_team'))
        self.assertFalse(async_to_sync(self.member.ahas_perm)('teams.view_team'))

    def test_removing_a_member_removes_their_team_permissions(self):
        """Catches copied grants surviving after a person leaves their team."""
        self.support.groups.add(self.group)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        set_membership(actor=self.lead, user=self.member, team=None)
        self.member.refresh_from_db()
        self.assertFalse(self.member.has_perm('teams.view_team'))
        self.assertTrue(self.member.is_staff)

    def test_personal_extras_survive_team_changes_and_revoke_immediately(self):
        """Catches ignoring extras, leaking them to teammates, or caching removed grants."""
        self.member.user_permissions.add(self.permission)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.assertTrue(async_to_sync(self.member.ahas_perm)('teams.view_team'))
        self.assertFalse(self.lead.has_perm('teams.view_team'))
        set_membership(actor=self.admin, user=self.member, team=self.sales)
        self.member.refresh_from_db()
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.member.user_permissions.remove(self.permission)
        self.assertFalse(self.member.has_perm('teams.view_team'))
        self.assertFalse(async_to_sync(self.member.ahas_perm)('teams.view_team'))

    def test_overlap_retains_access_until_both_sources_are_removed(self):
        """Catches treating removal of one source as removal of effective access."""
        self.support.groups.add(self.group)
        self.member.user_permissions.add(self.permission)
        self.member.user_permissions.clear()
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.member.user_permissions.add(self.permission)
        self.support.is_active = False
        self.support.save()
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.assertIn(self.member, User.objects.with_perm('teams.view_team'))
        self.member.user_permissions.clear()
        self.assertFalse(self.member.has_perm('teams.view_team'))

    def test_personal_grants_work_without_a_team_but_not_for_customers_or_inactive_staff(self):
        """Catches requiring a team for extras or granting access to ineligible accounts."""
        for user in (self.available, self.customer):
            user.user_permissions.add(self.permission)
        self.assertTrue(self.available.has_perm('teams.view_team'))
        self.assertIn(self.available, User.objects.with_perm('teams.view_team'))
        self.assertFalse(self.customer.has_perm('teams.view_team'))
        self.assertNotIn(self.customer, User.objects.with_perm('teams.view_team'))
        self.available.is_active = False
        self.available.save()
        self.assertFalse(self.available.has_perm('teams.view_team'))
        self.assertNotIn(self.available, User.objects.with_perm('teams.view_team'))

    def test_legacy_group_links_do_not_grant_new_access_after_conversion(self):
        """Catches accidentally keeping a second, hidden live group assignment mechanism."""
        self.available.groups.add(self.group)
        self.assertFalse(self.available.has_perm('teams.view_team'))

    def test_permission_lookup_returns_only_eligible_accounts(self):
        """Catches listing inactive, unrelated, or directly granted users as authorized."""
        # Isolate this lookup from sample administrators installed by staging migrations.
        User.objects.exclude(pk__in=[self.admin.pk, self.lead.pk, self.second_lead.pk,
                                    self.member.pk, self.outsider.pk, self.available.pk,
                                    self.customer.pk]).delete()
        inactive = create_account('inactive@example.com', is_staff=True, team=self.support, is_active=False)
        self.support.groups.add(self.group)
        self.customer.groups.add(self.group)
        expected = {'admin@example.com', 'lead@example.com', 'second-lead@example.com', 'member@example.com'}
        self.assertSetEqual(set(User.objects.with_perm('teams.view_team').values_list('email', flat=True)), expected)
        self.assertSetEqual(
            set(User.objects.with_perm(self.permission, include_superusers=False).values_list('email', flat=True)),
            {'lead@example.com', 'second-lead@example.com', 'member@example.com'},
        )
        self.assertFalse(inactive.has_perm('teams.view_team'))


class MembershipTests(TeamScenario):
    def test_staff_user_belongs_to_at_most_one_team(self):
        """Catches adding a second membership without removing the previous one."""
        self.assertIsNone(self.available.team)
        self.assertFalse(Team.objects.filter(members=self.available).exists())

        set_membership(actor=self.admin, user=self.available, team=self.support)
        set_membership(actor=self.admin, user=self.available, team=self.sales)

        self.available.refresh_from_db()
        self.assertTrue(self.available.is_staff)
        self.assertEqual(self.available.team, self.sales)
        self.assertQuerySetEqual(
            Team.objects.filter(members=self.available), [self.sales],
        )

    def test_lead_can_assign_available_staff_and_remove_ordinary_members(self):
        """Catches denying legitimate membership management or changing account roles."""
        set_membership(actor=self.lead, user=self.available, team=self.support)
        self.available.refresh_from_db()
        self.assertEqual(self.available.team, self.support)
        self.assertFalse(self.available.is_team_lead)
        set_membership(actor=self.lead, user=self.member, team=None)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.team)
        self.assertTrue(self.member.is_staff)

    def test_lead_cannot_move_other_teams_members_or_manage_protected_roles(self):
        """Catches stealing members, transferring them, or modifying any lead/admin/customer."""
        for target, destination in (
            (self.outsider, self.support), (self.outsider, None),
            (self.member, self.sales), (self.lead, None), (self.second_lead, None),
            (self.admin, self.support), (self.customer, self.support),
        ):
            with self.subTest(target=target.email, destination=destination):
                before = User.objects.filter(pk=target.pk).values().get()
                with self.assertRaises(PermissionDenied):
                    set_membership(actor=self.lead, user=target, team=destination)
                self.assertEqual(User.objects.filter(pk=target.pk).values().get(), before)

    def test_members_customers_and_anonymous_visitors_cannot_assign_staff(self):
        """Catches authorization based only on the target's eligibility."""
        for actor in (self.member, self.customer, AnonymousUser()):
            with self.subTest(actor=str(actor)):
                with self.assertRaises(PermissionDenied):
                    set_membership(actor=actor, user=self.available, team=self.support)
                self.available.refresh_from_db()
                self.assertIsNone(self.available.team)

    def test_deactivated_lead_cannot_use_an_already_loaded_identity(self):
        """Catches trusting a stale actor object after an administrator revokes access."""
        User.objects.filter(pk=self.lead.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            set_membership(actor=self.lead, user=self.available, team=self.support)
        self.available.refresh_from_db()
        self.assertIsNone(self.available.team)

    def test_superuser_can_transfer_a_member_between_teams(self):
        """Catches incorrectly applying the lead's transfer restriction to administrators."""
        set_membership(actor=self.admin, user=self.outsider, team=self.support)
        self.outsider.refresh_from_db()
        self.assertEqual(self.outsider.team, self.support)
        self.assertFalse(self.outsider.is_team_lead)

    def test_team_with_members_cannot_be_deleted_until_members_are_reassigned(self):
        """Catches cascading team deletion that destroys accounts or leaves them orphaned."""
        with self.assertRaises(ProtectedError):
            self.sales.delete()
        self.assertTrue(Team.objects.filter(pk=self.sales.pk).exists())
        self.outsider.refresh_from_db()
        self.assertEqual(self.outsider.team, self.sales)
        set_membership(actor=self.admin, user=self.outsider, team=None)
        self.sales.delete()
        self.assertTrue(User.objects.filter(pk=self.outsider.pk).exists())


class LeadAdminTests(TeamScenario):
    def setUp(self):
        self.client.login(email='LEAD@example.com', password=PASSWORD)

    def test_lead_only_sees_own_staff_and_available_staff_in_account_list(self):
        """Catches exposing other teams, customers, or administrators in the account list."""
        response = self.client.get(reverse('admin:accounts_user_changelist'))
        self.assertEqual(response.status_code, 200)
        for email in ('member@example.com', 'available@example.com', 'second-lead@example.com'):
            self.assertContains(response, email)
        for email in ('outsider@example.com', 'customer@example.com', 'admin@example.com'):
            self.assertNotContains(response, email)

    def test_lead_can_assign_and_remove_staff_through_admin(self):
        """Catches a UI save reporting success without applying the requested membership."""
        url = reverse('admin:accounts_user_change', args=[self.available.pk])
        for destination, expected in ((str(self.support.pk), self.support), ('', None)):
            with self.subTest(destination=destination):
                response = self.client.post(url, {'team': destination, '_save': 'Save'})
                self.assertEqual(response.status_code, 302)
                self.available.refresh_from_db()
                self.assertEqual(self.available.team, expected)

    def test_forged_account_fields_cannot_escalate_or_rewrite_an_identity(self):
        """Catches hidden fields still being accepted by the server during membership edits."""
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.available.pk]), {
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
        self.assertFalse(self.available.is_blocked)
        self.assertFalse(self.available.is_superuser)
        self.assertFalse(self.available.is_team_lead)
        self.assertTrue(self.available.check_password(PASSWORD))
        self.assertFalse(self.available.groups.exists())
        self.assertFalse(self.available.user_permissions.exists())

    def test_forged_destination_cannot_transfer_an_own_member(self):
        """Catches accepting a team ID omitted from the lead's visible choices."""
        response = self.client.post(reverse('admin:accounts_user_change', args=[self.member.pk]), {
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
                response = self.client.post(reverse('admin:accounts_user_change', args=[target.pk]), {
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

    def test_lead_cannot_create_accounts_reset_passwords_or_manage_groups_and_teams(self):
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
                self.assertNotContains(response, 'Sales')
                response = self.client.post(reverse('admin:teams_team_change', args=[self.sales.pk]),
                                            {'name': 'Stolen', '_save': 'Save'})
                self.assertIn(response.status_code, (302, 403, 404))
        self.sales.refresh_from_db()
        self.assertEqual(self.sales.name, 'Sales')


class SuperuserTeamAdminTests(TeamScenario):
    def test_superuser_sees_team_permissions_but_can_only_add_personal_extras(self):
        """Catches hidden team permissions, duplicate grants, discarded saves, and unaudited changes."""
        from auditlog.models import LogEntry
        extra = Permission.objects.get(content_type__app_label='teams', codename='change_team')
        self.support.groups.add(self.group, Group.objects.create(name='Empty group'))
        self.client.force_login(self.admin)
        url = reverse('admin:accounts_user_change', args=[self.member.pk])
        response = self.client.get(url)
        choices = response.context['adminform'].form.fields['user_permissions'].queryset
        self.assertIn(self.permission, choices)
        self.assertContains(response, "(added through teams)")
        self.assertIn(extra, choices)
        data = {
            'email': self.member.email, 'first_name': 'Alex', 'last_name': 'Rivera',
            'is_staff': 'on', 'is_active': 'on', 'team': self.support.pk,
            'user_permissions': [extra.pk], '_save': 'Save',
        }
        forged = {**data, 'user_permissions': [self.permission.pk]}
        rejected = self.client.post(url, forged)
        self.assertEqual(rejected.status_code, 200)
        self.assertIn('user_permissions', rejected.context['adminform'].form.errors)
        self.assertFalse(self.member.user_permissions.exists())
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertTrue(self.member.has_perm('teams.change_team'))
        self.assertFalse(self.lead.has_perm('teams.change_team'))
        self.assertTrue(LogEntry.objects.filter(
            object_id=str(self.member.pk), action='UPDATE',
            changes__changes__user_permissions__after=[extra.pk],
        ).exists())
        # An existing overlap must remain editable and survive an ordinary save.
        self.member.user_permissions.add(self.permission)
        response = self.client.get(url)
        self.assertIn(self.permission, response.context['adminform'].form.fields['user_permissions'].queryset)
        data['user_permissions'] = [extra.pk, self.permission.pk]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        data['user_permissions'] = []
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(self.member.has_perm('teams.change_team'))
        self.assertTrue(self.member.has_perm('teams.view_team'))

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
        for actor in (self.lead, self.member, self.available, self.customer, None):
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
                    self.assertEqual(response.status_code, 403 if actor and actor.is_staff else 302)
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


class TeamDeactivationTests(TeamScenario):
    def test_deactivation_revokes_permissions_immediately_and_reactivation_restores_them(self):
        """Catches cached grants and permission lookups ignoring team activation."""
        self.support.groups.add(self.group)
        self.sales.groups.add(self.group)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        from .audit import record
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
                self.assertEqual(self.client.get(reverse('admin:accounts_user_changelist')).status_code, 403)
                response = self.client.post(
                    reverse('admin:accounts_user_change', args=[self.available.pk]),
                    {'team': self.support.pk, '_save': 'Save'},
                )
                self.assertEqual(response.status_code, 403)
        self.available.refresh_from_db()
        self.assertIsNone(self.available.team_id)
