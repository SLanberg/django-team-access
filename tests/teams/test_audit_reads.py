"""Object reads are recorded; navigation and audit browsing stay silent."""
from auditlog.models import LogEntry
from django.test import TestCase
from django.urls import reverse
from tests.helpers import create_account, AuditAdminSetup
from teams.services import set_membership


class ReadHistoryTests(AuditAdminSetup, TestCase):
    def test_staff_profile_views_are_logged_but_other_reads_are_not(self):
        """Catches blanket GET logging, missing VIEW, and history access generating entries."""
        profile = reverse('admin:accounts_user_change', args=[self.member.pk])
        for _ in range(2):
            self.assertEqual(self.client.get(profile).status_code, 200)
        for url in (reverse('admin:index'), reverse('admin:accounts_user_changelist'),
                    reverse('admin:auditlog_logentry_changelist'),
                    reverse('admin:accounts_user_history', args=[self.member.pk]),
                    reverse('admin:accounts_user_add')):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.events(), ['VIEW', 'VIEW'])

    def test_lead_can_view_a_staff_profile_with_one_view_entry(self):
        """Catches read logging being restricted to superusers instead of authorized viewers."""
        self.client.force_login(self.lead)
        response = self.client.get(reverse('admin:accounts_staffmembership_change', args=[self.member.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.events(), ['VIEW'])
        self.assertEqual(LogEntry.objects.get().user_email, self.lead.email)

    def test_history_is_searchable_filterable_and_read_only_for_superusers(self):
        """Catches unreadable events, broken filters, unauthorized access, and editable logs."""
        set_membership(actor=self.admin, user=self.member, team=self.team)
        self.save_staff_profile(first_name='Changed')
        url = reverse('admin:auditlog_logentry_changelist')
        response = self.client.get(url, {'action__exact': 'ADD_MEMBER', 'q': self.member.email})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cl'].result_count, 1)
        self.assertContains(response, 'ADD_MEMBER')
        entry = LogEntry.objects.first()
        detail = reverse('admin:auditlog_logentry_change', args=[entry.pk])
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.post(detail, {'user_email': 'forged@example.com'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('admin:auditlog_logentry_add')).status_code, 403)
        self.assertEqual(self.client.post(reverse('admin:auditlog_logentry_delete', args=[entry.pk]), {'post': 'yes'}).status_code, 403)
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(detail).status_code, 403)
        self.assertEqual(self.events(), ['ADD_MEMBER', 'UPDATE'])

    def test_superuser_views_application_objects_but_not_audit_entries(self):
        """Catches missing object VIEW events and audit browsing that creates more logs."""
        customer = create_account('detail-customer@example.com')
        objects = [('teams_team', self.team), ('auth_group', self.group), ('accounts_user', customer)]
        for route, obj in objects:
            with self.subTest(model=route):
                before = LogEntry.objects.count()
                response = self.client.get(reverse(f'admin:{route}_change', args=[obj.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(LogEntry.objects.count(), before + 1)
                entry = LogEntry.objects.latest('pk')
                self.assertEqual(entry.action, 'VIEW')
                self.assertEqual(entry.object_type, obj._meta.label_lower)
                self.assertEqual(entry.object_id, str(obj.pk))
                self.assertEqual(entry.user_email, self.admin.email)
        target = LogEntry.objects.latest('pk')
        before = LogEntry.objects.count()
        for _ in range(2):
            response = self.client.get(reverse('admin:auditlog_logentry_change', args=[target.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(LogEntry.objects.count(), before)
        self.assertEqual(self.events(), ['VIEW'] * 3)

    def test_changelists_search_filters_and_pagination_are_unlogged(self):
        """Catches recording list traffic as object VIEW events."""
        for route in ('teams_team', 'auth_group', 'accounts_user', 'auditlog_logentry'):
            url = reverse(f'admin:{route}_changelist')
            for params in ({}, {'q': 'Support'}, {'p': '0'}, {'o': '1'}):
                with self.subTest(route=route, params=params):
                    self.assertEqual(self.client.get(url, params).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:accounts_user_changelist'),
                                         {'is_staff__exact': '1'}).status_code, 200)
        self.assertEqual(self.events(), [])

    def test_lead_team_detail_reads_record_one_view(self):
        """Catches authorized team reads being omitted for non-superusers."""
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(reverse('admin:teams_team_change', args=[self.team.pk])).status_code, 200)
        self.assertEqual(self.events(), ['VIEW'])
        entry = LogEntry.objects.get()
        self.assertEqual(entry.actor_id, self.lead.pk)
        self.assertEqual(entry.object_type, 'teams.team')
        self.assertEqual(entry.object_id, str(self.team.pk))
