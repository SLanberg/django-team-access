"""Audit contracts exercised through real admin requests and membership commands."""
import json
from unittest.mock import patch

from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.test import TestCase
from django.urls import reverse

from tests.helpers import PASSWORD, create_account
from teams.models import Team
from teams.services import set_membership


class ActionHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser(
            'audit-admin@example.com', PASSWORD, first_name='Audit', last_name='Admin',
        )
        cls.team = Team.objects.create(name='Support')
        cls.other = Team.objects.create(name='Operations')
        cls.lead = create_account('audit-lead@example.com', is_staff=True,
                                  team=cls.team, is_team_lead=True)
        cls.member = create_account('audit-member@example.com', is_staff=True)
        cls.group = Group.objects.create(name='Readers')
        cls.second_group = Group.objects.create(name='Editors')

    def setUp(self):
        self.client.force_login(self.admin)

    def events(self):
        return list(LogEntry.objects.order_by('pk').values_list('action', flat=True))

    def team_save(self, **overrides):
        data = {'name': self.team.name, 'description': self.team.description,
                'is_active': 'on', 'groups': [], '_save': 'Save'}
        data.update(overrides)
        return self.client.post(reverse('admin:teams_team_change', args=[self.team.pk]), data)

    def user_save(self, **overrides):
        self.member.refresh_from_db()
        data = {'email': self.member.email, 'first_name': self.member.first_name,
                'last_name': self.member.last_name, 'is_staff': 'on',
                'is_active': 'on' if self.member.is_active else '',
                'is_team_lead': 'on' if self.member.is_team_lead else '',
                'team': self.member.team_id or '', '_save': 'Save'}
        data.update(overrides)
        return self.client.post(reverse('admin:accounts_user_change', args=[self.member.pk]), data)

    def test_actor_id_survives_email_change_and_account_deletion(self):
        """Catches resolving authors by mutable email or losing IDs on deletion."""
        actor_id = self.admin.pk
        original_email = self.admin.email
        url = reverse('admin:teams_team_change', args=[self.team.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.admin.email = 'renamed-audit-admin@example.com'
        self.admin.save(update_fields=['email'])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.admin.delete()
        entries = list(LogEntry.objects.filter(action='VIEW').order_by('pk'))
        self.assertEqual([entry.actor_id for entry in entries], [actor_id, actor_id])
        self.assertEqual([entry.user_email for entry in entries],
                         [original_email, 'renamed-audit-admin@example.com'])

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
        response = self.team_save(name='Renamed', description='Updated', is_active='',
                                  groups=[self.second_group.pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['UPDATE', 'DEACTIVATE', 'LINK_GROUP', 'UNLINK_GROUP'])
        self.team.refresh_from_db()
        self.assertFalse(self.team.is_active)
        response = self.team_save(is_active='', groups=[self.second_group.pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(LogEntry.objects.count(), 4)
        # Reactivation is a generic object update, with no separate ACTIVATE event.
        self.team_save(groups=[self.second_group.pk])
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
        self.assertEqual(self.user_save(team=self.team.pk, is_team_lead='on').status_code, 302)
        self.assertEqual(self.user_save(team=self.other.pk, is_team_lead='').status_code, 302)
        self.assertEqual(self.events(), [
            'ADD_MEMBER', 'ASSIGN_LEAD', 'REMOVE_MEMBER', 'ADD_MEMBER', 'REMOVE_LEAD',
        ])
        for entry in LogEntry.objects.all():
            self.assertEqual(entry.object_type, 'accounts.user')
            self.assertEqual(entry.object_id, str(self.member.pk))

    def test_staff_details_and_status_use_distinct_events(self):
        """Catches status-only saves being mislabeled UPDATE and no-op saves being logged."""
        self.assertEqual(self.user_save(first_name='Updated', last_name='Name').status_code, 302)
        self.assertEqual(self.user_save(is_active='').status_code, 302)
        self.assertEqual(self.user_save(is_active='').status_code, 302)
        self.assertEqual(self.user_save(is_active='on').status_code, 302)
        self.assertEqual(self.events(), ['UPDATE', 'DEACTIVATE', 'ACTIVATE'])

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

    def test_failed_profile_render_does_not_record_a_successful_view(self):
        """Catches logging a VIEW before the profile actually renders successfully."""
        with patch('django.template.response.TemplateResponse.render',
                   side_effect=RuntimeError('Cannot render profile')):
            with self.assertRaises(RuntimeError):
                self.client.get(reverse('admin:accounts_user_change', args=[self.member.pk]))
        self.assertEqual(self.events(), [])

    def test_combined_profile_and_membership_edit_records_each_event_once(self):
        """Catches suppressing a real profile edit when a membership changes in the same save."""
        self.assertEqual(self.user_save(first_name='Changed', team=self.team.pk,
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

    def test_failed_or_denied_requests_do_not_log(self):
        """Catches attempted edits and unsuccessful reads being mistaken for completed actions."""
        self.assertEqual(self.team_save(name='').status_code, 200)
        self.assertEqual(self.user_save(email='bad-email').status_code, 200)
        self.client.force_login(self.lead)
        self.assertEqual(self.client.post(reverse('admin:teams_team_add'), {'name': 'Denied'}).status_code, 403)
        # The scoped queryset conceals this account and redirects instead of exposing it.
        self.assertEqual(self.client.get(reverse('admin:accounts_staffmembership_change', args=[self.admin.pk])).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('admin:accounts_user_change', args=[self.member.pk])).status_code, 302)
        self.assertEqual(self.events(), [])

    def test_membership_command_is_atomic_and_rejects_denied_operations(self):
        """Catches logs surviving rollback and logging before authorization succeeds."""
        with self.assertRaises(PermissionDenied):
            set_membership(actor=self.member, user=self.lead, team=None)
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                set_membership(actor=self.admin, user=self.member, team=self.team)
                raise RuntimeError('Abort operation')
        self.member.refresh_from_db()
        self.assertIsNone(self.member.team_id)
        self.assertEqual(self.events(), [])
        set_membership(actor=self.admin, user=self.member, team=self.team)
        set_membership(actor=self.admin, user=self.member, team=self.team)
        self.assertEqual(self.events(), ['ADD_MEMBER'])

    def test_audit_failure_rolls_back_team_and_group_changes(self):
        """Catches business data committing when its required audit entry fails."""
        with patch('teams.admin.record', side_effect=RuntimeError('Storage failed')):
            with self.assertRaises(RuntimeError):
                self.team_save(name='Must roll back', groups=[self.group.pk])
        self.team.refresh_from_db()
        self.assertEqual(self.team.name, 'Support')
        self.assertFalse(self.team.groups.exists())
        self.assertEqual(self.events(), [])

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

    def test_history_is_searchable_filterable_and_read_only_for_superusers(self):
        """Catches unreadable events, broken filters, unauthorized access, and editable logs."""
        set_membership(actor=self.admin, user=self.member, team=self.team)
        self.user_save(first_name='Changed')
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

    def test_direct_model_changes_are_not_automatically_logged(self):
        """Catches signals logging migrations, fixtures, and automated model operations."""
        team = Team.objects.create(name='Automated team')
        self.member.team = team
        self.member.save()
        team.groups.add(self.group)
        self.assertEqual(self.events(), [])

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

    def test_single_and_bulk_deletion_record_one_delete_per_selected_object(self):
        """Catches missing bulk history, duplicate deletion logs, and lost target identities."""
        single_id = self.group.pk
        url = reverse('admin:auth_group_delete', args=[single_id])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.events(), [])
        self.assertEqual(self.client.post(url, {'post': 'yes'}).status_code, 302)
        another = Group.objects.create(name='Also delete')
        selected = [self.second_group.pk, another.pk]
        response = self.client.post(reverse('admin:auth_group_changelist'), {
            'action': 'delete_selected', '_selected_action': selected, 'post': 'yes',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.events(), ['DELETE'] * 3)
        self.assertSetEqual(set(LogEntry.objects.values_list('object_id', flat=True)),
                            {str(pk) for pk in [single_id, *selected]})
        self.assertFalse(Group.objects.filter(pk__in=[single_id, *selected]).exists())
        self.assertTrue(all(entry.action == 'DELETE' for entry in LogEntry.objects.all()))

    def test_failed_single_and_bulk_deletion_leave_no_history(self):
        """Catches audit entries surviving errors after single or bulk deletion begins."""
        from django.db.models import QuerySet
        for bulk in (False, True):
            with self.subTest(bulk=bulk):
                url = reverse('admin:auth_group_changelist') if bulk else reverse(
                    'admin:auth_group_delete', args=[self.group.pk])
                data = {'post': 'yes'}
                if bulk:
                    data.update(action='delete_selected', _selected_action=[self.group.pk])
                original_delete = QuerySet.delete

                def delete_then_fail(queryset):
                    original_delete(queryset)
                    raise RuntimeError('Deletion failed')

                with patch.object(QuerySet, 'delete', delete_then_fail) if bulk else patch.object(
                    Group, 'delete', side_effect=RuntimeError('Deletion failed')
                ):
                    with self.assertRaises(RuntimeError):
                        self.client.post(url, data)
                self.assertTrue(Group.objects.filter(pk=self.group.pk).exists())
                self.assertEqual(self.events(), [])

    def test_protected_deletion_missing_detail_and_invalid_group_edits_do_not_log(self):
        """Catches recording confirmations, protected deletes, redirects, or validation errors."""
        self.member.team = self.team
        self.member.save()
        response = self.client.post(reverse('admin:teams_team_delete', args=[self.team.pk]), {'post': 'yes'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Team.objects.filter(pk=self.team.pk).exists())
        self.assertEqual(self.client.get(reverse('admin:auth_group_change', args=[999999])).status_code, 302)
        self.assertEqual(self.client.post(reverse('admin:auth_group_change', args=[self.group.pk]),
                                         {'name': '', '_save': 'Save'}).status_code, 200)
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

    def test_superuser_can_delete_another_user_with_one_durable_delete_entry(self):
        """Catches user-specific cascades dropping the new deletion event or its target ID."""
        target_id = self.member.pk
        response = self.client.post(reverse('admin:accounts_user_delete', args=[target_id]), {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(get_user_model().objects.filter(pk=target_id).exists())
        self.assertEqual(self.events(), ['DELETE'])
        entry = LogEntry.objects.get()
        self.assertEqual(entry.user_email, self.admin.email)
        self.assertEqual(entry.object_type, 'accounts.user')
        self.assertEqual(entry.object_id, str(target_id))

    def test_superuser_self_deletion_keeps_the_delete_entry(self):
        """Catches the old actor ForeignKey cascading the action's own audit entry."""
        actor_email = self.admin.email
        actor_id = self.admin.pk
        response = self.client.post(reverse('admin:accounts_user_delete', args=[actor_id]), {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(get_user_model().objects.filter(pk=actor_id).exists())
        self.assertEqual(self.events(), ['DELETE'])
        entry = LogEntry.objects.get()
        self.assertEqual(entry.user_email, actor_email)
        self.assertEqual(entry.object_id, str(actor_id))

    def test_bulk_deletion_including_actor_keeps_all_delete_entries(self):
        """Catches deleting the actor cascading all audit entries in the bulk action."""
        actor_email = self.admin.email
        selected = [self.admin.pk, self.member.pk]
        response = self.client.post(reverse('admin:accounts_user_changelist'), {
            'action': 'delete_selected', '_selected_action': selected, 'post': 'yes',
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(get_user_model().objects.filter(pk__in=selected).exists())
        self.assertEqual(self.events(), ['DELETE', 'DELETE'])
        self.assertSetEqual(set(LogEntry.objects.values_list('object_id', flat=True)),
                            {str(pk) for pk in selected})
        self.assertSetEqual(set(LogEntry.objects.values_list('user_email', flat=True)), {actor_email})
