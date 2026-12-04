from django.conf import settings
from django.db import migrations


def narrator_leads_team_b(apps, schema_editor):
    if settings.APP_ENV != 'staging':
        return
    User = apps.get_model('accounts', 'User')
    Team = apps.get_model('teams', 'Team')
    database = schema_editor.connection.alias
    team = Team.objects.using(database).get(name='Team B')
    User.objects.using(database).filter(email__iexact='marla.singer@fightclub.example').update(
        is_staff=True, is_superuser=True, is_team_lead=False, team=None,
    )
    User.objects.using(database).filter(email__iexact='narrator@fightclub.example').update(
        is_staff=True, is_superuser=False, is_team_lead=True, team=team,
    )


class Migration(migrations.Migration):
    dependencies = [('accounts', '0003_seed_teams_and_users')]

    operations = [
        migrations.RunPython(narrator_leads_team_b, migrations.RunPython.noop),
    ]
