"""Import only facts present in legacy events, then observe current membership."""
from django.db import migrations
from django.utils import timezone


def backfill(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    History = apps.get_model('accounts', 'TeamMembershipHistory')
    Log = apps.get_model('auditlog', 'LogEntry')
    database = schema_editor.connection.alias
    states = {}
    for event in Log.objects.using(database).filter(
        changes__object_type='accounts.user',
        action__in=['ADD_MEMBER', 'REMOVE_MEMBER', 'ASSIGN_LEAD', 'REMOVE_LEAD'],
    ).order_by('created_at', 'pk').iterator():
        if not event.object_id or not event.object_id.isdecimal():
            continue
        user_id = int(event.object_id)
        team_id = event.changes.get('team_id')
        if not isinstance(team_id, int) or isinstance(team_id, bool) or team_id <= 0:
            continue
        if event.action == 'REMOVE_MEMBER':
            state = (None, False)
        elif event.action == 'ADD_MEMBER':
            state = (team_id, None)
        else:
            current_team = states.get(user_id, (team_id, None))[0]
            state = (current_team, event.action == 'ASSIGN_LEAD')
        states[user_id] = state
        History.objects.using(database).create(
            user_id=user_id, user_label=event.object_repr, team_id=state[0],
            team_name=None, is_lead=state[1], created_at=event.created_at, kind='legacy',
        )
    observed_at = timezone.now()
    for user in User.objects.using(database).filter(is_staff=True).select_related('team').iterator():
        History.objects.using(database).create(
            user_id=user.pk, user_label=user.email, team_id=user.team_id,
            team_name=user.team.name if user.team_id else None,
            is_lead=user.is_team_lead, created_at=observed_at, kind='baseline',
        )


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0008_teammembershiphistory'),
        ('auditlog', '0002_import_admin_history'),
    ]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
