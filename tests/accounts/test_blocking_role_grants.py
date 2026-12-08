"""Lead authority and separate employee grants for customer and staff blocking."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from auditlog.models import LogEntry
from tests.helpers import BlockingSetup


class BlockingRoleGrantTests(BlockingSetup, TestCase):
    def test_lead_can_block_and_unblock_customer_without_grants_in_editor(self):
        """Catches role authorization working only on commands or requiring grants."""
        self.client.force_login(self.lead)
        listing = reverse('admin:accounts_customer_changelist')
        self.assertContains(self.client.get(listing), self.customer.email)
        page = reverse('admin:accounts_customer_change', args=[self.customer.pk])
        self.assertContains(self.client.get(page), 'name="is_blocked"')
        for data, expected, action in (
            ({'_save': 'Save', 'is_blocked': 'on'}, True, 'BLOCK'),
            ({'_save': 'Save'}, False, 'UNBLOCK'),
        ):
            response = self.client.post(page, data)
            self.assertEqual(response.status_code, 302)
            self.customer.refresh_from_db()
            self.assertEqual(self.customer.is_blocked, expected)
            self.assertEqual(LogEntry.objects.get(action=action).user_email, self.lead.email)

    def test_lead_can_block_and_unblock_customer_without_grants_by_command(self):
        """Catches direct requests still requiring a lead to have customer grants."""
        self.client.force_login(self.lead)
        for operation, expected in (('block', True), ('unblock', False)):
            response = self.client.post(self.url(self.customer, operation, section='customer'))
            self.assertEqual(response.status_code, 302)
            self.customer.refresh_from_db()
            self.assertEqual(self.customer.is_blocked, expected)

    def test_staff_grants_allow_unassigned_employees(self):
        """Catches ignoring staff grants or requiring assignment before blocking."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        self.client.force_login(self.operator)
        for operation, expected in (('block', True), ('unblock', False)):
            response = self.client.post(self.url(self.staff, operation, section='staffmembership'))
            self.assertEqual(response.status_code, 302)
            self.staff.refresh_from_db()
            self.assertEqual(self.staff.is_blocked, expected)
            self.assertIsNone(self.staff.team_id)

    def test_staff_grants_allow_own_team_employee_in_editor(self):
        """Catches command authorization leaving the employee's visible form unusable."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        User.objects.filter(pk=self.staff.pk).update(team=self.team)
        self.client.force_login(self.operator)
        page = reverse('admin:accounts_staffmembership_change', args=[self.staff.pk])
        self.assertContains(self.client.get(page), 'name="is_blocked"')
        for data, expected in (({'_save': 'Save', 'is_blocked': 'on'}, True),
                               ({'_save': 'Save'}, False)):
            response = self.client.post(page, data)
            self.assertEqual(response.status_code, 302)
            self.staff.refresh_from_db()
            self.assertEqual(self.staff.is_blocked, expected)
            self.assertEqual(self.staff.team_id, self.team.pk)

    def test_staff_grants_do_not_allow_other_teams_or_leads(self):
        """Catches a staff grant bypassing team boundaries or protected lead roles."""
        self.grant('block_staffmembership', 'unblock_staffmembership')
        self.client.force_login(self.operator)
        for target in (self.lead, self.other_staff, self.other_lead):
            with self.subTest(target=target.email):
                response = self.client.post(self.url(target, 'block', section='staffmembership'))
                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)

    def test_staff_grant_does_not_allow_customer_blocking(self):
        """Catches using staff permission as a blanket account blocking grant."""
        self.grant('block_staffmembership')
        self.client.force_login(self.operator)
        response = self.client.post(self.url(self.customer, 'block', section='customer'))
        self.assertEqual(response.status_code, 403)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_blocked)

    def test_customer_grant_does_not_allow_staff_blocking(self):
        """Catches customer blocking permission authorizing employee blocking."""
        self.grant('block_customer')
        self.client.force_login(self.operator)
        response = self.client.post(self.url(self.staff, 'block', section='staffmembership'))
        self.assertEqual(response.status_code, 403)
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_blocked)

    def test_staff_block_grant_does_not_allow_unblocking(self):
        """Catches a staff block permission also granting its reverse transition."""
        self.grant('block_staffmembership')
        User.objects.filter(pk=self.staff.pk).update(is_blocked=True)
        self.client.force_login(self.operator)
        response = self.client.post(self.url(self.staff, 'unblock', section='staffmembership'))
        self.assertEqual(response.status_code, 403)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_blocked)
