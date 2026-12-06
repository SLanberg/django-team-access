"""Reconcile grants exactly before removing legacy authorization sources.

Run while staff access and permission/membership writes are stopped. Conflicts
abort the entire migration; resolve them explicitly before retrying.
"""
import hashlib

from django.db import migrations, models
from django.utils import timezone


def reconcile(apps, schema_editor):
    db = schema_editor.connection.alias
    User = apps.get_model('accounts', 'User')
    Team = apps.get_model('teams', 'Team')
    Group = apps.get_model('auth', 'Group')
    Snapshot = apps.get_model('accounts', 'LegacyAccessSnapshot')
    History = apps.get_model('accounts', 'TeamMembershipHistory')
    users = list(User.objects.using(db).filter(is_staff=True).order_by('pk'))
    teams = {t.pk: t for t in Team.objects.using(db).all()}
    team_grants = {
        pk: set(t.groups.using(db).values_list('permissions', flat=True)) - {None}
        for pk, t in teams.items()
    }
    desired, snapshots, team_sets = {}, {}, {}
    conflicts = []
    for user in users:
        personal = set(user.user_permissions.using(db).values_list('pk', flat=True))
        inherited = team_grants.get(user.team_id, set()) if user.team_id and teams[user.team_id].is_active else set()
        desired[user.pk] = inherited | personal
        snapshots[user.pk] = {
            'team_id': user.team_id, 'is_team_lead': user.is_team_lead,
            'group_ids': list(user.groups.using(db).values_list('pk', flat=True)),
            'personal_permission_ids': sorted(personal),
            'effective_permission_ids': sorted(desired[user.pk]),
            'is_active': user.is_active, 'is_superuser': user.is_superuser,
        }
        if user.is_superuser or not user.team_id:
            continue
        grants = frozenset(desired[user.pk])
        if not teams[user.team_id].is_active and grants:
            conflicts.append(f'user {user.pk}: inactive team {user.team_id} has legacy grants')
        team_sets.setdefault(user.team_id, set()).add(grants)
    for team_id, sets in team_sets.items():
        if len(sets) > 1:
            conflicts.append(f'team {team_id}: members have different legacy permission sets')
    if conflicts:
        raise RuntimeError('Team-only rollout aborted; no grants changed: ' + '; '.join(conflicts))

    def grant_group(grants):
        digest = hashlib.sha256(','.join(map(str, sorted(grants))).encode()).hexdigest()
        name = f'Legacy access {digest}'
        # Never reuse a possibly edited group from an earlier/manual operation.
        if Group.objects.using(db).filter(name=name).exists():
            raise RuntimeError(f'Rollout group name already exists: {name}')
        group = Group.objects.using(db).create(name=name)
        group.permissions.set(grants)
        return group

    groups = {}
    def group_for(grants):
        key = frozenset(grants)
        if key not in groups:
            groups[key] = grant_group(grants)
        return groups[key]

    for team_id, sets in team_sets.items():
        grants = set(next(iter(sets)))
        missing = grants - team_grants[team_id]
        if missing:
            teams[team_id].groups.add(group_for(missing))
    destinations = {}
    for user in users:
        Snapshot.objects.using(db).create(user_id=user.pk, grants=snapshots[user.pk])
        if not user.is_superuser and not user.team_id and desired[user.pk]:
            key = frozenset(desired[user.pk])
            if key not in destinations:
                group = group_for(key)
                name = group.name.replace('Legacy access ', 'Legacy team ')
                if Team.objects.using(db).filter(name=name).exists():
                    raise RuntimeError(f'Rollout team name already exists: {name}')
                team = Team.objects.using(db).create(name=name, description='Legacy grants preserved at team-only cutover.')
                team.groups.add(group)
                destinations[key] = team
            user.team_id = destinations[key].pk
            user.save(using=db, update_fields=['team'])
            History.objects.using(db).create(
                user_id=user.pk, user_label=user.email, team_id=user.team_id,
                team_name=destinations[key].name, is_lead=user.is_team_lead,
            )
        if not user.is_superuser:
            actual = set()
            team = Team.objects.using(db).get(pk=user.team_id) if user.team_id else None
            if team and team.is_active:
                actual = set(team.groups.using(db).values_list('permissions', flat=True)) - {None}
            if actual != desired[user.pk]:
                raise RuntimeError(f'Permission mismatch for user {user.pk}; cutover aborted')
        user.groups.clear()
        user.user_permissions.clear()


class Migration(migrations.Migration):
    atomic = True
    dependencies = [('accounts', '0009_backfill_team_history'), ('teams', '0003_team_is_active')]
    operations = [
        migrations.CreateModel(
            name='LegacyAccessSnapshot',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('user_id', models.PositiveBigIntegerField(unique=True)),
                ('grants', models.JSONField()),
                ('created_at', models.DateTimeField(default=timezone.now, editable=False)),
            ],
        ),
        migrations.RunPython(reconcile),
    ]
