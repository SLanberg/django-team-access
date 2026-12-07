"""Initialize an empty staging database with the local demo dataset."""
from contextlib import contextmanager

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test.utils import override_settings

from accounts.models import StagingDemoSetup, TeamMembershipHistory
from teams.models import Team


@contextmanager
def setup_lock():
    # Hold a session lock across migrations and seeding so two launchers cannot
    # both decide the same PostgreSQL database is empty.
    if connection.vendor != 'postgresql':
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_lock(736421090)')
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock(736421090)')


def has_application_data():
    # Schema metadata and generated permissions are expected on an empty install.
    metadata = {'django_migrations', 'django_content_type', 'auth_permission'}
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names(cursor):
            if table not in metadata:
                cursor.execute(f'SELECT 1 FROM {connection.ops.quote_name(table)} LIMIT 1')
                if cursor.fetchone():
                    return True
    return False


class Command(BaseCommand):
    help = 'Initialize fresh staging with 7 staff (1 superuser) and 5,000 customers.'

    def handle(self, *args, **options):
        if settings.APP_ENV != 'staging':
            raise CommandError('Demo setup is allowed only in staging; production is unchanged.')
        with setup_lock():
            self.initialize(options['verbosity'])

    def initialize(self, verbosity):
        fresh = not connection.introspection.table_names()
        if fresh:
            # There are no users or legacy grants to review. Apply schema without
            # the historical staging samples, then create the current demo below.
            with override_settings(APP_ENV='production'):
                call_command('migrate', interactive=False, verbosity=verbosity)
        else:
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError(
                    'Existing staging database has pending migrations. Follow the '
                    'README rollout review and run python manage.py migrate manually; '
                    'setup_staging does not upgrade existing databases.'
                )
        if StagingDemoSetup.objects.filter(key='default').exists():
            if verbosity:
                self.stdout.write('Staging demo already initialized; existing data preserved.')
            return
        if has_application_data():
            if verbosity:
                self.stdout.write('Existing staging data detected; demo setup skipped. Data preserved.')
            return

        with transaction.atomic():
            self.create_demo()
            StagingDemoSetup.objects.create(key='default')
        if verbosity:
            self.stdout.write(self.style.SUCCESS('Staging initialized: 7 staff and 5,000 customers.'))
            self.stdout.write('Local demo only: admin@example.com / admin; other staff password: staging-demo')

    def create_demo(self):
        User = get_user_model()
        teams = {name: Team.objects.create(name=name) for name in ('Tech Support', 'Operations Team')}
        shared_grants = [('teams', 'view_team'), ('accounts', 'view_user'),
                         ('accounts', 'view_customer'), ('accounts', 'change_customer')]
        for team_name, group_name in [('Tech Support', 'Tech Support Agents'),
                                      ('Operations Team', 'Operations Coordinators')]:
            group = Group.objects.create(name=group_name)
            grants = shared_grants[:]
            if team_name == 'Operations Team':
                grants += [('auditlog', 'view_logentry'), ('accounts', 'export_customer')]
            group.permissions.set([
                Permission.objects.get(content_type__app_label=app, codename=code)
                for app, code in grants
            ])
            teams[team_name].groups.add(group)

        staff = [User.objects.create_superuser(
            'admin@example.com', 'admin', first_name='Staging', last_name='Admin',
        )]
        for email, first, last, team, lead in [
            ('tyler.durden', 'Tyler', 'Durden', 'Tech Support', True),
            ('robert.paulson', 'Robert', 'Paulson', 'Tech Support', False),
            ('angel.face', 'Angel', 'Face', 'Tech Support', False),
            ('narrator', 'Edward', 'Norton', 'Operations Team', True),
            ('richard.chesler', 'Richard', 'Chesler', 'Operations Team', False),
            ('lou', 'Raymond', 'Hessel', 'Operations Team', False),
        ]:
            staff.append(User.objects.create_user(
                f'{email}@fightclub.example', 'staging-demo', first_name=first,
                last_name=last, is_staff=True, team=teams[team], is_team_lead=lead,
            ))
        TeamMembershipHistory.objects.bulk_create([
            TeamMembershipHistory(
                user_id=user.pk, user_label=user.email, team_id=user.team_id,
                team_name=user.team.name if user.team_id else None,
                is_lead=user.is_team_lead, kind='baseline',
            ) for user in staff
        ])
        first_names = ('Alex', 'Sam', 'Jordan', 'Morgan', 'Taylor', 'Casey', 'Jamie', 'Robin')
        last_names = ('Rivera', 'Lee', 'Patel', 'Chen', 'Smith', 'Garcia', 'Brown', 'Wilson')
        User.objects.bulk_create([
            User(email=f'customer{number:05d}@staging.example',
                 first_name=first_names[(number - 1) % len(first_names)],
                 last_name=last_names[((number - 1) // len(first_names)) % len(last_names)],
                 password=make_password(None))
            for number in range(1, 5001)
        ], batch_size=500)
