"""Read-only preflight for the destructive team-only access migration."""
import json
from importlib import import_module

from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.db.migrations.loader import MigrationLoader

# Use the frozen migration contract for both reporting and enforcement.
inspect_team_cutover = import_module('accounts.migrations.0010_team_only_access').inspect_team_cutover


class Command(BaseCommand):
    help = 'Report permission losses and increases before the team-only cutover.'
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
        if not report['increases_approved']:
            raise CommandError(
                'Permission increases require review. Set TEAM_CUTOVER_APPROVAL to the '
                'reported approval_fingerprint only after approving all listed increases.',
                returncode=1,
            )
