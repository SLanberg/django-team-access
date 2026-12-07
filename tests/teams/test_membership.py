"""Who can assign, transfer, and remove team members."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from teams.models import Team
from teams.services import set_membership
from tests.helpers import TeamSetup


User = get_user_model()


class MembershipTests(TeamSetup, TestCase):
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
