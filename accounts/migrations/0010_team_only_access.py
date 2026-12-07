"""Validate team coverage before snapshotting and clearing legacy staff grants."""

import hashlib
import json
import os

from django.db import migrations, models
from django.utils import timezone


def inspect_team_cutover(apps, database):
    # Freeze this contract with the migration; the command uses the same check.
    User = apps.get_model('accounts', 'User')
    Permission = apps.get_model('auth', 'Permission')
    labels = {
        pk: f'{app}.{code}' for pk, app, code in
        Permission.objects.using(database).values_list('pk', 'content_type__app_label', 'codename')
    }
    losses, increases, state = [], [], []
    for user in User.objects.using(database).filter(is_staff=True).select_related('team').order_by('pk'):
        personal = set(user.user_permissions.using(database).values_list('pk', flat=True))
        groups = sorted(user.groups.using(database).values_list('pk', flat=True))
        legacy = personal | (set(user.groups.using(database).values_list('permissions', flat=True)) - {None})
        team_groups, team_grants = [], set()
        if user.team_id:
            team_groups = sorted(user.team.groups.using(database).values_list('pk', flat=True))
            if user.team.is_active:
                team_grants = set(user.team.groups.using(database).values_list('permissions', flat=True)) - {None}
        row = {
            'user_id': user.pk, 'email': user.email, 'is_active': user.is_active,
            'team_id': user.team_id,
            'team_name': user.team.name if user.team_id else None,
            'team_active': user.team.is_active if user.team_id else None,
        }
        state.append(dict(row, is_superuser=user.is_superuser,
            is_team_lead=user.is_team_lead, personal=sorted(personal), groups=groups,
            legacy=sorted(legacy), team_groups=team_groups, team_grants=sorted(team_grants)))
        if user.is_superuser:
            continue
        if legacy - team_grants:
            losses.append(dict(row, missing_permissions=sorted(labels[pk] for pk in legacy - team_grants)))
        if team_grants - legacy:
            increases.append(dict(row, gained_permissions=sorted(labels[pk] for pk in team_grants - legacy)))
    fingerprint = hashlib.sha256(json.dumps(
        {'version': 1, 'database': database, 'staff': state, 'permissions': sorted(labels.items())},
        sort_keys=True, separators=(',', ':'),
    ).encode()).hexdigest()
    approved = not increases or os.environ.get('TEAM_CUTOVER_APPROVAL') == fingerprint
    return {
        'increases_approved': approved, 'ready_for_cutover': not losses and approved,
        'staff_checked': len(state), 'affected_staff': losses,
        'permission_increases': increases, 'approval_fingerprint': fingerprint,
        'safe_to_clear_legacy_grants': not losses,
    }


def require_safe_cutover(apps, schema_editor):
    database = schema_editor.connection.alias
    report = inspect_team_cutover(apps, database)
    if report['affected_staff']:
        affected = ', '.join(f"{row['user_id']} ({row['email']})" for row in report['affected_staff'])
        raise RuntimeError(
            'Team cutover blocked: legacy permissions would be lost for staff: '
            + affected + f'. Run check_team_cutover --database {database}, review membership '
            'and team grants, then retry migrate. No legacy grants were cleared.'
        )
    if not report['increases_approved']:
        raise RuntimeError(
            'Team cutover blocked: permission increases require approval of the current state. '
            f'Run check_team_cutover --database {database}, review permission_increases, '
            'then set TEAM_CUTOVER_APPROVAL to the reported approval_fingerprint and retry. '
            'No legacy grants were cleared.'
        )


def snapshot_legacy_access(apps, schema_editor):
    db = schema_editor.connection.alias
    User = apps.get_model('accounts', 'User')
    Team = apps.get_model('teams', 'Team')
    Snapshot = apps.get_model('accounts', 'LegacyAccessSnapshot')
    users = list(User.objects.using(db).filter(is_staff=True).order_by('pk'))
    teams = {t.pk: t for t in Team.objects.using(db).all()}
    team_grants = {
        pk: set(t.groups.using(db).values_list('permissions', flat=True)) - {None}
        for pk, t in teams.items()
    }
    for user in users:
        personal = set(user.user_permissions.using(db).values_list('pk', flat=True))
        inherited = team_grants.get(user.team_id, set()) if user.team_id and teams[user.team_id].is_active else set()
        Snapshot.objects.using(db).create(user_id=user.pk, grants={
            'team_id': user.team_id, 'is_team_lead': user.is_team_lead,
            'group_ids': list(user.groups.using(db).values_list('pk', flat=True)),
            'personal_permission_ids': sorted(personal),
            'effective_permission_ids': sorted(inherited | personal),
            'is_active': user.is_active, 'is_superuser': user.is_superuser,
        })
        user.groups.clear()
        user.user_permissions.clear()


class Migration(migrations.Migration):
    atomic = True
    dependencies = [('accounts', '0009_backfill_team_history'), ('teams', '0003_team_is_active')]
    operations = [
        migrations.RunPython(require_safe_cutover, migrations.RunPython.noop),
        migrations.CreateModel(
            name='LegacyAccessSnapshot',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('user_id', models.PositiveBigIntegerField(unique=True)),
                ('grants', models.JSONField()),
                ('created_at', models.DateTimeField(default=timezone.now, editable=False)),
            ],
        ),
        migrations.RunPython(snapshot_legacy_access),
    ]
