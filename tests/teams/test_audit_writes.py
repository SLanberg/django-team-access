"""Successful changes record their meaning once."""
import json
from auditlog.models import LogEntry
from django.test import TestCase
from django.urls import reverse
from tests.helpers import PASSWORD, create_account, AuditAdminSetup
from teams.models import Team


class WriteHistoryTests(AuditAdminSetup, TestCase):
    def test_create_team_records_create_and_each_initial_group_link_once(self):
        """Catches duplicate native additions and missing initial group-link events."""
        response = self.client.post(reverse('admin:teams_team_add'), {
            'name': 'New team', 'description': 'New description', 'is_active': 'on',
            'groups': [self.group.pk, self.second_group.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['CREATE', 'LINK_GROUP', 'LINK_GROUP'])
        team = Team.objects.get(name='New team')
        for entry in LogEntry.objects.all():
            self.assertEqual(entry.actor_id, self.admin.pk)
            self.assertEqual(entry.user_email, self.admin.email)
            self.assertEqual(entry.object_type, 'teams.team')
            self.assertEqual(entry.object_id, str(team.pk))

    def test_team_changes_record_separate_semantic_events_and_noop_is_silent(self):
        """Catches treating a combined save as one UPDATE or logging unchanged fields."""
        self.team.groups.add(self.group)
        response = self.save_team(name='Renamed', description='Updated', is_active='',
                                  groups=[self.second_group.pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['UPDATE', 'DEACTIVATE', 'LINK_GROUP', 'UNLINK_GROUP'])
        self.team.refresh_from_db()
        self.assertFalse(self.team.is_active)
        response = self.save_team(is_active='', groups=[self.second_group.pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(LogEntry.objects.count(), 4)
        # Reactivation is a generic object update, with no separate ACTIVATE event.
        self.save_team(groups=[self.second_group.pk])
        self.assertEqual(self.events(), ['UPDATE', 'DEACTIVATE', 'LINK_GROUP', 'UNLINK_GROUP', 'UPDATE'])

    def test_lead_membership_requests_record_once_without_update(self):
        """Catches a service event being duplicated by native admin change logging."""
        self.client.force_login(self.lead)
        url = reverse('admin:accounts_staffmembership_change', args=[self.member.pk])
        for team in (str(self.team.pk), str(self.team.pk), ''):
            self.assertEqual(self.client.post(url, {'team': team, '_save': 'Save'}).status_code, 302)
        self.assertEqual(self.events(), ['ADD_MEMBER', 'REMOVE_MEMBER'])
        self.assertTrue(all(entry.user_email == self.lead.email for entry in LogEntry.objects.all()))

    def test_superuser_transfer_and_lead_marks_have_one_entry_per_event(self):
        """Catches missing transfer removal, repeated lead events, or a redundant UPDATE."""
        self.assertEqual(self.save_staff_profile(team=self.team.pk, is_team_lead='on').status_code, 302)
        self.assertEqual(self.save_staff_profile(team=self.other.pk, is_team_lead='').status_code, 302)
        self.assertEqual(self.events(), [
            'ADD_MEMBER', 'ASSIGN_LEAD', 'REMOVE_MEMBER', 'ADD_MEMBER', 'REMOVE_LEAD',
        ])
        for entry in LogEntry.objects.all():
            self.assertEqual(entry.object_type, 'accounts.user')
            self.assertEqual(entry.object_id, str(self.member.pk))

    def test_staff_details_and_status_use_distinct_events(self):
        """Catches status-only saves being mislabeled UPDATE and no-op saves being logged."""
        self.assertEqual(self.save_staff_profile(first_name='Updated', last_name='Name').status_code, 302)
        self.assertEqual(self.save_staff_profile(is_active='').status_code, 302)
        self.assertEqual(self.save_staff_profile(is_active='').status_code, 302)
        self.assertEqual(self.save_staff_profile(is_active='on').status_code, 302)
        self.assertEqual(self.events(), ['UPDATE', 'DEACTIVATE', 'ACTIVATE'])

    def test_combined_profile_and_membership_edit_records_each_event_once(self):
        """Catches suppressing a real profile edit when a membership changes in the same save."""
        self.assertEqual(self.save_staff_profile(first_name='Changed', team=self.team.pk,
                                       is_active='').status_code, 302)
        self.assertEqual(self.events(), ['ADD_MEMBER', 'DEACTIVATE', 'UPDATE'])

    def test_superuser_customer_reads_edits_and_staff_creation_have_object_history(self):
        """Catches restricting generic object history to staff profile events."""
        customer = create_account('audit-customer@example.com')
        url = reverse('admin:accounts_user_change', args=[customer.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {
            'email': customer.email, 'first_name': 'New', 'last_name': 'Name',
            'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        response = self.client.post(reverse('admin:accounts_user_add'), {
            'email': 'new-staff@example.com', 'first_name': 'New', 'last_name': 'Staff',
            'is_staff': 'on', 'is_active': 'on', 'usable_password': 'true',
            'password1': PASSWORD, 'password2': PASSWORD, '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['VIEW', 'UPDATE', 'CREATE'])

    def test_group_creation_and_team_deletion_have_object_history(self):
        """Catches missing generic events and duplicate native Django entries."""
        response = self.client.post(reverse('admin:auth_group_add'), {'name': 'Logged group', '_save': 'Save'})
        self.assertEqual(response.status_code, 302)
        response = self.client.post(reverse('admin:teams_team_delete', args=[self.other.pk]), {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['CREATE', 'DELETE'])

    def test_password_change_records_update_without_secrets(self):
        """Catches the separate password screen bypassing logging or disclosing passwords."""
        response = self.client.post(reverse('admin:auth_user_password_change', args=[self.member.pk]), {
            'password1': 'New-secret-password-583!', 'password2': 'New-secret-password-583!',
            'usable_password': 'true',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['UPDATE'])
        entry = LogEntry.objects.get()
        self.assertNotIn('New-secret', json.dumps(entry.changes))
        self.member.refresh_from_db()
        self.assertNotIn(self.member.password, json.dumps(entry.changes))

    def test_group_updates_include_permission_changes_and_ignore_unchanged_saves(self):
        """Catches ignored many-to-many edits and logging saves without changes."""
        from django.contrib.auth.models import Permission
        url = reverse('admin:auth_group_change', args=[self.group.pk])
        permission = Permission.objects.get(content_type__app_label='teams', codename='view_team')
        for data in ({'name': 'Updated group'}, {'name': 'Updated group'},
                     {'name': 'Updated group', 'permissions': [permission.pk]}):
            self.assertEqual(self.client.post(url, dict(data, _save='Save')).status_code, 302)
        self.assertEqual(self.events(), ['UPDATE', 'UPDATE'])
        self.assertTrue(self.group.permissions.filter(pk=permission.pk).exists())
