"""Audit records retain actors and targets after accounts or objects are deleted."""
from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from tests.helpers import AuditAdminSetup


class DurableHistoryTests(AuditAdminSetup, TestCase):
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
