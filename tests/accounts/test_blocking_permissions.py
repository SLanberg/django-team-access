"""Which roles can block or unblock each kind of account."""
from django.test import TestCase
from auditlog.models import LogEntry
from accounts.models import User
from tests.helpers import BlockingSetup


class BlockingPermissionTests(BlockingSetup, TestCase):
    def test_operator_can_block_customer(self):
        """Catches permitted operator block requests failing to change state or record the actor."""
        self.grant('block_customer', 'block_staffmembership')
        self.client.force_login(self.operator)
        target = self.customer
        User.objects.filter(pk=target.pk).update(is_blocked=False)

        response = self.client.post(self.url(target, 'block', section='customer'))

        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertTrue(target.is_blocked)
        entry = LogEntry.objects.get(action='BLOCK', object_id=str(target.pk))
        self.assertEqual(entry.user_email, self.operator.email)
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_operator_can_unblock_customer(self):
        """Catches permitted operator unblock requests failing to change state or record the actor."""
        self.grant('unblock_customer', 'unblock_staffmembership')
        self.client.force_login(self.operator)
        target = self.customer
        User.objects.filter(pk=target.pk).update(is_blocked=True)

        response = self.client.post(self.url(target, 'unblock', section='customer'))

        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertFalse(target.is_blocked)
        entry = LogEntry.objects.get(action='UNBLOCK', object_id=str(target.pk))
        self.assertEqual(entry.user_email, self.operator.email)
        self.assertEqual(LogEntry.objects.count(), 1)

    def test_lead_can_block_customer_and_ordinary_staff(self):
        """Catches permitted lead block requests failing to change state or record the actor."""
        User.objects.filter(pk=self.staff.pk).update(team=self.team)
        self.grant('block_customer', 'block_staffmembership')
        self.client.force_login(self.lead)
        for target, section in ((self.customer, 'customer'), (self.staff, 'staffmembership'),):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=False)

                response = self.client.post(self.url(target, 'block', section=section))

                self.assertEqual(response.status_code, 302)
                target.refresh_from_db()
                self.assertTrue(target.is_blocked)
                entry = LogEntry.objects.get(action='BLOCK', object_id=str(target.pk))
                self.assertEqual(entry.user_email, self.lead.email)
        self.assertEqual(LogEntry.objects.count(), 2)

    def test_lead_can_unblock_customer_and_ordinary_staff(self):
        """Catches permitted lead unblock requests failing to change state or record the actor."""
        User.objects.filter(pk=self.staff.pk).update(team=self.team)
        self.grant('unblock_customer', 'unblock_staffmembership')
        self.client.force_login(self.lead)
        for target, section in ((self.customer, 'customer'), (self.staff, 'staffmembership'),):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=True)

                response = self.client.post(self.url(target, 'unblock', section=section))

                self.assertEqual(response.status_code, 302)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
                entry = LogEntry.objects.get(action='UNBLOCK', object_id=str(target.pk))
                self.assertEqual(entry.user_email, self.lead.email)
        self.assertEqual(LogEntry.objects.count(), 2)

    def test_root_can_block_customers_staff_leads_and_superusers(self):
        """Catches permitted root block requests failing to change state or record the actor."""
        self.client.force_login(self.root)
        for target in (self.customer, self.staff, self.other_lead, self.other_root):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=False)

                response = self.client.post(self.url(target, 'block', section='user'))

                self.assertEqual(response.status_code, 302)
                target.refresh_from_db()
                self.assertTrue(target.is_blocked)
                entry = LogEntry.objects.get(action='BLOCK', object_id=str(target.pk))
                self.assertEqual(entry.user_email, self.root.email)
        self.assertEqual(LogEntry.objects.count(), 4)

    def test_root_can_unblock_customers_staff_leads_and_superusers(self):
        """Catches permitted root unblock requests failing to change state or record the actor."""
        self.client.force_login(self.root)
        for target in (self.customer, self.staff, self.other_lead, self.other_root):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=True)

                response = self.client.post(self.url(target, 'unblock', section='user'))

                self.assertEqual(response.status_code, 302)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
                entry = LogEntry.objects.get(action='UNBLOCK', object_id=str(target.pk))
                self.assertEqual(entry.user_email, self.root.email)
        self.assertEqual(LogEntry.objects.count(), 4)

    def test_operator_cannot_block_without_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct block request."""
        self.client.force_login(self.operator)
        for target, section in (
            (self.customer, 'customer'),
            (self.staff, 'staffmembership'),
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=False)

                response = self.client.post(self.url(target, 'block', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_operator_cannot_unblock_without_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct unblock request."""
        self.client.force_login(self.operator)
        for target, section in (
            (self.customer, 'customer'),
            (self.staff, 'staffmembership'),
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=True)

                response = self.client.post(self.url(target, 'unblock', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertTrue(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_lead_cannot_block_without_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct block request."""
        self.client.force_login(self.lead)
        for target, section in (
            (self.customer, 'customer'),
            (self.staff, 'staffmembership'),
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=False)

                response = self.client.post(self.url(target, 'block', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_lead_cannot_unblock_without_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct unblock request."""
        self.client.force_login(self.lead)
        for target, section in (
            (self.customer, 'customer'),
            (self.staff, 'staffmembership'),
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=True)

                response = self.client.post(self.url(target, 'unblock', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertTrue(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_operator_cannot_block_protected_staff_even_with_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct block request."""
        self.grant('block_customer', 'block_staffmembership')
        self.client.force_login(self.operator)
        for target, section in (
            (self.staff, 'staffmembership'),
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=False)

                response = self.client.post(self.url(target, 'block', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_operator_cannot_unblock_protected_staff_even_with_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct unblock request."""
        self.grant('unblock_customer', 'unblock_staffmembership')
        self.client.force_login(self.operator)
        for target, section in (
            (self.staff, 'staffmembership'),
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=True)

                response = self.client.post(self.url(target, 'unblock', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertTrue(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_lead_cannot_block_leads_and_superusers_even_with_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct block request."""
        self.grant('block_customer', 'block_staffmembership')
        self.client.force_login(self.lead)
        for target, section in (
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=False)

                response = self.client.post(self.url(target, 'block', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertFalse(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())

    def test_lead_cannot_unblock_leads_and_superusers_even_with_permission(self):
        """Catches a missing grant or protected role being bypassed by a direct unblock request."""
        self.grant('unblock_customer', 'unblock_staffmembership')
        self.client.force_login(self.lead)
        for target, section in (
            (self.other_lead, 'staffmembership'),
            (self.other_root, 'staffmembership'),
        ):
            with self.subTest(target=target.email):
                User.objects.filter(pk=target.pk).update(is_blocked=True)

                response = self.client.post(self.url(target, 'unblock', section=section))

                self.assertEqual(response.status_code, 403)
                target.refresh_from_db()
                self.assertTrue(target.is_blocked)
        self.assertFalse(LogEntry.objects.exists())
