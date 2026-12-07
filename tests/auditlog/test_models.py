"""Historical values remain readable after their application records disappear."""
import json
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import models
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from tests.helpers import PASSWORD, run_django, temporary_database
from teams.models import Team
from auditlog.models import LogEntry


class HistoricalSnapshotTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.team = Team.objects.create(name='Historical Support')
        cls.other_team = Team.objects.create(name='Historical Operations')
        cls.actor = get_user_model().objects.create_superuser(
            'historical-actor@example.com', PASSWORD, first_name='Audit', last_name='Actor', team=cls.team,
        )
        cls.reader = get_user_model().objects.create_superuser(
            'historical-reader@example.com', PASSWORD, first_name='Audit', last_name='Reader',
        )
        cls.target = Group.objects.create(name='Historical target')

    def setUp(self):
        self.client.force_login(self.actor)

    def open_target(self):
        self.assertEqual(self.client.get(reverse('admin:auth_group_change', args=[self.target.pk])).status_code, 200)
        return LogEntry.objects.latest('pk')

    def actor_save(self, **overrides):
        data = {
            'email': self.actor.email, 'first_name': self.actor.first_name, 'last_name': self.actor.last_name,
            'team': self.actor.team_id, 'is_staff': 'on', 'is_superuser': 'on', 'is_active': 'on', '_save': 'Save',
        }
        data.update(overrides)
        return self.client.post(reverse('admin:accounts_user_change', args=[self.actor.pk]), data)

    def test_log_schema_uses_required_value_fields_and_no_relationships(self):
        """Catches reintroducing actor/target foreign keys or making mandatory snapshots nullable."""
        fields = {field.name: field for field in LogEntry._meta.fields}
        self.assertSetEqual(set(fields), {'id', 'actor_id', 'user_email', 'team_name', 'action',
                                         'object_repr', 'object_id', 'changes', 'created_at'})
        self.assertFalse(any(field.is_relation for field in fields.values()))
        for name in ('user_email', 'team_name', 'action', 'object_repr', 'object_id'):
            self.assertIsInstance(fields[name], models.CharField)
        self.assertIsInstance(fields['changes'], models.JSONField)
        self.assertIsInstance(fields['created_at'], models.DateTimeField)
        for name in ('user_email', 'action', 'object_repr', 'changes', 'created_at'):
            self.assertFalse(fields[name].null)
        self.assertTrue(fields['team_name'].null)
        self.assertTrue(fields['object_id'].null)
        self.assertIsInstance(fields['actor_id'], models.PositiveBigIntegerField)
        self.assertTrue(fields['actor_id'].null)

    def test_snapshot_and_export_survive_actor_team_and_target_changes_and_deletions(self):
        """Catches dynamic identity resolution or cascading changes to historical values."""
        entry = self.open_target()
        original = LogEntry.objects.filter(pk=entry.pk).values().get()
        self.assertEqual(entry.user_email, 'historical-actor@example.com')
        self.assertEqual(entry.team_name, 'Historical Support')
        self.assertEqual(entry.object_repr, 'Historical target')
        self.actor.email = 'renamed-actor@example.com'
        self.actor.team = self.other_team
        self.actor.save()
        self.team.name = 'Renamed old team'
        self.team.save()
        self.target.name = 'Renamed target'
        self.target.save()
        self.actor.delete()
        self.team.delete()
        self.other_team.delete()
        self.target.delete()
        self.assertEqual(LogEntry.objects.filter(pk=entry.pk).values().get(), original)
        # Exporting is a plain value lookup, after all related objects are gone.
        exported = list(LogEntry.objects.filter(pk=entry.pk).values(
            'user_email', 'team_name', 'action', 'object_repr', 'object_id', 'changes', 'created_at',
        ))
        self.assertEqual(exported[0]['user_email'], 'historical-actor@example.com')
        self.assertEqual(exported[0]['team_name'], 'Historical Support')
        self.client.force_login(self.reader)
        response = self.client.get(reverse('admin:auditlog_logentry_change', args=[entry.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'historical-actor@example.com')
        self.assertContains(response, 'Historical Support')
        self.assertContains(response, 'Historical target')
        self.assertEqual(LogEntry.objects.filter(pk=entry.pk).values().get(), original)

    def test_admin_can_delete_a_previous_actor_their_team_and_the_affected_object(self):
        """Catches admin cascade permission checks still treating logs as dependent user records."""
        entry = self.open_target()
        original = LogEntry.objects.filter(pk=entry.pk).values().get()
        self.client.force_login(self.reader)
        for route, obj in (('accounts_user', self.actor), ('teams_team', self.team), ('auth_group', self.target)):
            self.assertEqual(self.client.post(reverse(f'admin:{route}_delete', args=[obj.pk]),
                                              {'post': 'yes'}).status_code, 302)
            self.assertEqual(LogEntry.objects.filter(pk=entry.pk).values().get(), original)

    def test_self_email_change_records_old_identity_and_next_action_uses_new_identity(self):
        """Catches snapshots being captured after saving the actor's own changed email."""
        self.assertEqual(self.actor_save(email='new-actor@example.com').status_code, 302)
        entry = LogEntry.objects.get()
        self.assertEqual(entry.action, 'UPDATE')
        self.assertEqual(entry.user_email, 'historical-actor@example.com')
        self.assertEqual(entry.team_name, 'Historical Support')
        next_entry = self.open_target()
        self.assertEqual(next_entry.user_email, 'new-actor@example.com')
        entry.refresh_from_db()
        self.assertEqual(entry.user_email, 'historical-actor@example.com')

    def test_self_membership_transfer_keeps_old_team_on_all_events(self):
        """Catches mixed or new-team snapshots across the two events of one transfer."""
        self.assertEqual(self.actor_save(team=self.other_team.pk).status_code, 302)
        self.assertEqual(list(LogEntry.objects.order_by('pk').values_list('action', 'team_name')), [
            ('REMOVE_MEMBER', 'Historical Support'), ('ADD_MEMBER', 'Historical Support'),
        ])
        self.assertEqual(self.open_target().team_name, 'Historical Operations')

    def test_renaming_actors_team_freezes_previous_name_for_the_entire_save(self):
        """Catches looking up the actor's team after its name has already been saved."""
        response = self.client.post(reverse('admin:teams_team_change', args=[self.team.pk]), {
            'name': 'New Support name', 'description': '', 'is_active': 'on',
            'groups': [self.target.pk], '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(LogEntry.objects.order_by('pk').values_list('action', 'team_name')), [
            ('UPDATE', 'Historical Support'), ('LINK_GROUP', 'Historical Support'),
        ])
        self.assertEqual(self.open_target().team_name, 'New Support name')

    def test_no_team_is_saved_as_null_and_does_not_change_after_assignment(self):
        """Catches empty-team history being filled using the actor's future membership."""
        self.client.force_login(self.reader)
        entry = self.open_target()
        self.assertIsNone(entry.team_name)
        self.reader.team = self.other_team
        self.reader.save()
        entry.refresh_from_db()
        self.assertIsNone(entry.team_name)

    def test_object_history_uses_snapshots_and_separates_same_ids_in_different_models(self):
        """Catches stale native histories, missing snapshots, and mixing target types by ID."""
        team = Team.objects.create(pk=10000, name='Type isolation team')
        group = Group.objects.create(pk=10000, name='Type isolation group')
        self.client.get(reverse('admin:teams_team_change', args=[team.pk]))
        self.client.get(reverse('admin:auth_group_change', args=[group.pk]))
        before = LogEntry.objects.count()
        response = self.client.get(reverse('admin:auth_group_history', args=[group.pk]))
        self.assertEqual(response.status_code, 200)
        entries = list(response.context['action_list'])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].object_type, 'auth.group')
        self.assertContains(response, 'historical-actor@example.com')
        self.assertContains(response, 'Historical Support')
        self.assertContains(response, 'VIEW')
        self.assertEqual(LogEntry.objects.count(), before)


    def test_recent_actions_remain_readable_after_actor_and_team_deletion(self):
        """Catches the homepage falling back to lifecycle-dependent Django admin logs."""
        entry = self.open_target()
        self.actor.delete()
        self.team.delete()
        self.client.force_login(self.reader)
        before = LogEntry.objects.count()
        response = self.client.get(reverse('admin:index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'historical-actor@example.com')
        self.assertContains(response, 'Historical Support')
        self.assertContains(response, reverse('admin:auditlog_logentry_change', args=[entry.pk]))
        self.assertEqual(LogEntry.objects.count(), before)


class LegacyHistoryMigrationTests(SimpleTestCase):
    def test_import_preserves_events_dates_and_unknown_identity_after_legacy_actor_deletion(self):
        """Catches lost legacy data, fabricated snapshots, duplicate imports, or lingering cascades."""
        with temporary_database() as database:
            result = run_django('''
import json
from datetime import datetime, timezone
from django.core.management import call_command
from django.contrib.admin.models import LogEntry as LegacyEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from auditlog.models import LogEntry
from teams.models import Team
call_command('migrate', 'auditlog', '0001_initial', verbosity=0)
# Stop before the membership backfill, which depends on the audit import.
call_command('migrate', 'accounts', '0008_teammembershiphistory', verbosity=0)
call_command('migrate', 'teams', verbosity=0)
call_command('migrate', 'admin', verbosity=0)
team = Team.objects.create(name='Current team, not historical')
user = get_user_model().objects.create_user('current-at-import@example.com',
    first_name='Legacy', last_name='Actor', is_staff=True, team=team)
when = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
ct = ContentType.objects.get_for_model(Team)
LegacyEntry.objects.create(user=user, content_type=ct, object_id=str(team.pk),
    object_repr='Old team name', action_flag=2, action_time=when,
    change_message=json.dumps([{'event': 'LINK_GROUP', 'details': {'group_id': 123}}]))
LegacyEntry.objects.create(user=user, content_type=ct, object_id='42',
    object_repr='Deleted object', action_flag=3, action_time=when, change_message='Old deletion')
call_command('migrate', 'auditlog', verbosity=0)
call_command('migrate', 'auditlog', verbosity=0)
rows = list(LogEntry.objects.order_by('pk').values())
first = rows[0]
user.delete()
team.delete()
print(json.dumps({
    'count': len(rows), 'first_email': first['user_email'], 'first_team': first['team_name'],
    'first_action': first['action'], 'first_date': first['created_at'].isoformat(),
    'first_repr': first['object_repr'], 'first_changes': first['changes'],
    'second_action': rows[1]['action'],
    'unchanged': rows == list(LogEntry.objects.order_by('pk').values()),
    'legacy_remaining': LegacyEntry.objects.count(),
}))
''', environment='production', variables={'DJANGO_SECRET_KEY': 'migration-test-secret'}, database=database)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['count'], 2)
        self.assertEqual(report['first_email'], 'Not recorded')
        self.assertIsNone(report['first_team'])
        self.assertEqual(report['first_action'], 'LINK_GROUP')
        self.assertEqual(report['first_date'], '2025-01-02T03:04:05+00:00')
        self.assertEqual(report['first_repr'], 'Old team name')
        self.assertEqual(report['first_changes']['group_id'], 123)
        self.assertEqual(report['first_changes']['object_type'], 'teams.team')
        self.assertEqual(report['first_changes']['legacy']['actor_email_at_import'], 'current-at-import@example.com')
        self.assertEqual(report['second_action'], 'DELETE')
        self.assertTrue(report['unchanged'])
        self.assertEqual(report['legacy_remaining'], 0)
