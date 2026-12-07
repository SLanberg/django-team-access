"""Read-only preflight for the destructive team-only access migration."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.db.migrations.loader import MigrationLoader

def inspect_team_cutover(apps, database):
    User = apps.get_model('accounts', 'User')
    Permission = apps.get_model('auth', 'Permission')
    labels = {
        pk: f'{app}.{code}' for pk, app, code in
        Permission.objects.using(database).values_list('pk', 'content_type__app_label', 'codename')
    }
    affected = []
    checked = 0
    for user in User.objects.using(database).filter(is_staff=True).select_related('team').order_by('pk'):
        checked += 1
        # Superusers retain the global permission bypass.
        if user.is_superuser:
            continue
        legacy = set(user.user_permissions.using(database).values_list('pk', flat=True))
        legacy.update(user.groups.using(database).values_list('permissions', flat=True))
        legacy.discard(None)
        team_permissions = set()
        if user.team_id and user.team.is_active:
            team_permissions.update(
                user.team.groups.using(database).values_list('permissions', flat=True)
            )
        missing = legacy - team_permissions
        if missing:
            affected.append({
                'user_id': user.pk, 'email': user.email, 'is_active': user.is_active,
                'team_id': user.team_id,
                'team_name': user.team.name if user.team_id else None,
                'team_active': user.team.is_active if user.team_id else None,
                'missing_permissions': sorted(labels[pk] for pk in missing),
            })
    return {
        'staff_checked': checked, 'affected_staff': affected,
        'safe_to_clear_legacy_grants': not affected,
    }



class Command(BaseCommand):
    help = 'Report legacy staff grants that would be lost in the team-only cutover.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--database', default='default')

    def handle(self, *args, **options):
        database = options['database']
        loader = MigrationLoader(connections[database])
        applied = loader.applied_migrations
        if ('accounts', '0010_team_only_access') in applied:
            raise CommandError(
                'Cutover already applied; legacy grants may have been cleared. '
                'Run this check against a pre-cutover database copy.'
            )
        required = {('accounts', '0009_backfill_team_history'), ('teams', '0003_team_is_active')}
        if not required.issubset(applied):
            raise CommandError('Prepare accounts through 0009 and teams through 0003 before checking.')

        # Current models may reference columns introduced after the cutover.
        apps = loader.project_state(list(applied)).apps
        report = inspect_team_cutover(apps, database)
        self.stdout.write(json.dumps(report, indent=2))
        affected = report['affected_staff']
        if affected:
            raise CommandError(
                f'{len(affected)} staff account(s) have legacy grants absent from their active team.',
                returncode=1,
            )
