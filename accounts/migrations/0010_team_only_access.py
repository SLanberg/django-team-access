"""Snapshot and clear legacy staff grants without reconciling team access."""

from django.db import migrations, models
from django.utils import timezone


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
