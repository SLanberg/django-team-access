from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations


def seed_teams_and_users(apps, schema_editor):
    if settings.APP_ENV != 'staging':
        return
    User = apps.get_model('accounts', 'User')
    Team = apps.get_model('teams', 'Team')
    database = schema_editor.connection.alias
    teams = {
        name: Team.objects.using(database).get_or_create(name=name)[0]
        for name in ('Team A', 'Team B')
    }
    users = [
        ('narrator', 'The Narrator', None, False, True),
        ('tyler.durden', 'Tyler Durden', 'Team A', True, False),
        ('robert.paulson', 'Robert Paulson', 'Team A', False, False),
        ('angel.face', 'Angel Face', 'Team A', False, False),
        ('marla.singer', 'Marla Singer', 'Team B', True, False),
        ('richard.chesler', 'Richard Chesler', 'Team B', False, False),
        ('lou', 'Lou', 'Team B', False, False),
    ]
    for login, name, team_name, is_lead, is_admin in users:
        User.objects.using(database).get_or_create(
            email__iexact=f'{login}@fightclub.example',
            defaults={
                'email': f'{login}@fightclub.example',
                'name': name,
                'password': make_password(None),
                'is_staff': True,
                'is_superuser': is_admin,
                'is_team_lead': is_lead,
                'team': teams.get(team_name),
            },
        )


class Migration(migrations.Migration):
    dependencies = [('accounts', '0002_initial')]

    operations = [
        migrations.RunPython(seed_teams_and_users, migrations.RunPython.noop),
    ]
