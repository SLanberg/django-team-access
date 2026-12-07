"""Exercise the documented SQLite export and PostgreSQL import with real databases."""
import json
from pathlib import Path
import tempfile

from django.db import connection
from django.test import SimpleTestCase
from unittest import skipUnless

from tests.helpers import run_django, temporary_database


@skipUnless(connection.vendor == 'postgresql', 'Requires a PostgreSQL test run')
class DatabaseTransferTests(SimpleTestCase):
    databases = {'default'}

    def test_sqlite_transfer_preserves_identity_permissions_and_history(self):
        """Catches missing rows, broken natural-key links, changed passwords, and stale sequences."""
        with tempfile.TemporaryDirectory() as directory, temporary_database(engine='sqlite') as source, temporary_database() as target:
            fixture = str(Path(directory) / 'transfer.json')
            exported = run_django('''
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.admin.models import LogEntry as AdminLog
from django.contrib.contenttypes.models import ContentType
from accounts.models import TeamMembershipHistory, LegacyAccessSnapshot
from auditlog.models import LogEntry
from teams.models import Team
call_command('migrate', verbosity=0)
User = get_user_model()
team = Team.objects.create(pk=41, name='Transfer support')
group = Group.objects.create(pk=51, name='Transfer readers')
group.permissions.add(Permission.objects.get(content_type__app_label='accounts', codename='view_customer'))
team.groups.add(group)
operator = User.objects.create_user('transfer@example.com', 'Transfer-password-719!', pk=101,
    first_name='Alex', last_name='Rivera', is_staff=True, team=team)
User.objects.create_user('blocked@example.com', 'Blocked-password-719!', pk=102,
    first_name='Sam', last_name='Lee', is_blocked=True)
TeamMembershipHistory.objects.create(user_id=101, user_label=operator.email,
    team_id=41, team_name=team.name, is_lead=False)
LegacyAccessSnapshot.objects.create(user_id=101, grants={'direct': ['accounts.view_customer']})
LogEntry.objects.create(actor_id=101, user_email=operator.email, team_name=team.name,
    action='CHANGE', object_id='102', object_repr='Customer before rename',
    changes={'object_type': 'accounts.user', 'note': 'Historical evidence'})
AdminLog.objects.create(user=operator, content_type=ContentType.objects.get_for_model(User),
    object_id='102', object_repr='Customer before rename', action_flag=2)
''' + f"call_command('dumpdata', all=True, natural_foreign=True, exclude=['contenttypes', 'auth.permission'], output={fixture!r}, verbosity=0)\n",
                environment='production', variables={'DJANGO_SECRET_KEY': 'transfer-test-secret'}, database=source)
            self.assertEqual(exported.returncode, 0, exported.stderr)
            imported = run_django('''
import json
from django.core.management import call_command
from django.contrib.auth import get_user_model, authenticate
from django.contrib.admin.models import LogEntry as AdminLog
from accounts.models import TeamMembershipHistory, LegacyAccessSnapshot
from auditlog.models import LogEntry
from teams.models import Team
from django.db import connection
call_command('migrate', verbosity=0)
''' + f"call_command('loaddata', {fixture!r}, verbosity=0)\n" + '''
User = get_user_model()
operator = User.objects.get(pk=101)
entry = LogEntry.objects.get()
admin_entry = AdminLog.objects.get()
history = TeamMembershipHistory.objects.get()
snapshot = LegacyAccessSnapshot.objects.get()
new_user = User.objects.create_user('after-transfer@example.com', 'Another-password-719!',
    first_name='New', last_name='Customer')
new_team = Team.objects.create(name='After transfer')
print(json.dumps({
    'backend': connection.vendor,
    'original_users': list(User.objects.exclude(pk=new_user.pk).order_by('pk').values_list('pk', 'email')),
    'login_id': authenticate(username='transfer@example.com', password='Transfer-password-719!').pk,
    'blocked': User.objects.get(pk=102).is_blocked,
    'team': [operator.team_id, operator.team.name],
    'permission': operator.has_perm('accounts.view_customer'),
    'audit': [entry.actor_id, entry.user_email, entry.team_name, entry.object_id, entry.changes],
    'admin_history': [admin_entry.user_id, admin_entry.content_type.app_label, admin_entry.content_type.model],
    'membership': [history.user_id, history.team_id, history.team_name],
    'legacy': [snapshot.user_id, snapshot.grants],
    'new_user_id': new_user.pk, 'new_team_id': new_team.pk,
}))
''', environment='production', variables={'DJANGO_SECRET_KEY': 'transfer-test-secret'}, database=target)
            self.assertEqual(imported.returncode, 0, imported.stderr)
            report = json.loads(imported.stdout)
            self.assertEqual(report.pop('backend'), 'postgresql')
            self.assertGreater(report.pop('new_user_id'), 102)
            self.assertGreater(report.pop('new_team_id'), 41)
            self.assertEqual(report, {
                'original_users': [[101, 'transfer@example.com'], [102, 'blocked@example.com']],
                'login_id': 101, 'blocked': True, 'team': [41, 'Transfer support'],
                'permission': True,
                'audit': [101, 'transfer@example.com', 'Transfer support', '102',
                          {'object_type': 'accounts.user', 'note': 'Historical evidence'}],
                'admin_history': [101, 'accounts', 'user'],
                'membership': [101, 41, 'Transfer support'],
                'legacy': [101, {'direct': ['accounts.view_customer']}],
            })
