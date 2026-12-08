"""Leads can block unassigned employees without first changing membership."""
from django.test import TestCase
from django.urls import reverse

from auditlog.models import LogEntry
from tests.helpers import BlockingSetup


class UnassignedBlockingTests(BlockingSetup, TestCase):
    def test_lead_can_block_unassigned_employee_without_grants(self):
        """Catches requiring team assignment or an extra grant before blocking."""
        self.client.force_login(self.lead)

        response = self.client.post(self.url(self.staff, 'block', section='staffmembership'))

        self.assertEqual(response.status_code, 302)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_blocked)
        self.assertIsNone(self.staff.team_id)
        entry = LogEntry.objects.get(action='BLOCK', object_id=str(self.staff.pk))
        self.assertEqual(entry.user_email, self.lead.email)

    def test_lead_can_block_unassigned_employee_through_form(self):
        """Catches a working command leaving the visible blocking form unusable."""
        self.client.force_login(self.lead)
        page = reverse('admin:accounts_staffmembership_change', args=[self.staff.pk])
        self.assertContains(self.client.get(page), 'name="is_blocked"')

        response = self.client.post(page, {'team': '', 'is_blocked': 'on', '_save': 'Save'})

        self.assertEqual(response.status_code, 302)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_blocked)
        self.assertIsNone(self.staff.team_id)
