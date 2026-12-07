"""Team grants and revocation determine staff access."""
from django.contrib.auth import get_user_model
from asgiref.sync import async_to_sync
from django.test import TestCase
from tests.helpers import create_account, TeamSetup
from teams.services import set_membership


User = get_user_model()


class TeamPermissionTests(TeamSetup, TestCase):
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

    def test_direct_grants_never_authorize_staff(self):
        """Catches personal grants bypassing team removal or deactivation."""
        self.member.user_permissions.add(self.permission)
        self.available.user_permissions.add(self.permission)
        self.support.groups.add(self.group)
        self.assertTrue(self.member.has_perm('teams.view_team'))
        self.support.is_active = False
        self.support.save()
        for user in (self.member, self.available):
            self.assertFalse(user.has_perm('teams.view_team'))
            self.assertFalse(async_to_sync(user.ahas_perm)('teams.view_team'))
            self.assertNotIn(user, User.objects.with_perm('teams.view_team'))
        self.support.is_active = True
        self.support.save()
        loaded_member = User.objects.get(pk=self.member.pk)
        set_membership(actor=self.admin, user=self.member, team=None)
        # Even a previously loaded identity must observe membership revocation.
        self.assertFalse(loaded_member.has_perm('teams.view_team'))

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
        expected = {'team-admin@example.com', 'lead@example.com', 'second-lead@example.com', 'member@example.com'}
        self.assertSetEqual(set(User.objects.with_perm('teams.view_team').values_list('email', flat=True)), expected)
        self.assertSetEqual(
            set(User.objects.with_perm(self.permission, include_superusers=False).values_list('email', flat=True)),
            {'lead@example.com', 'second-lead@example.com', 'member@example.com'},
        )
        self.assertFalse(inactive.has_perm('teams.view_team'))
