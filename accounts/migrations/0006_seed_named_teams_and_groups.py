from django.conf import settings
from django.db import migrations


def seed_named_teams_and_groups(apps, schema_editor):
    if settings.APP_ENV != 'staging':
        return
    database = schema_editor.connection.alias
    Team = apps.get_model('teams', 'Team')
    User = apps.get_model('accounts', 'User')
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    # Default permissions normally appear after migrations; ensure the sample
    # grants also exist when migrating a fresh database.
    grants = {}
    for app_label, model in [('teams', 'team'), ('accounts', 'user'), ('admin', 'logentry')]:
        content_type, _ = ContentType.objects.using(database).get_or_create(
            app_label=app_label, model=model,
        )
        permission, _ = Permission.objects.using(database).get_or_create(
            content_type=content_type, codename=f'view_{model}',
            defaults={'name': f'Can view {model}'},
        )
        grants[model] = permission
    for old_name, name in [('Team A', 'Tech Support'), ('Team B', 'Operations Team')]:
        old_team = Team.objects.using(database).filter(name=old_name).first()
        team = Team.objects.using(database).filter(name=name).first()
        if old_team and team:
            User.objects.using(database).filter(team_id=old_team.pk).update(team_id=team.pk)
            team.groups.add(*old_team.groups.using(database).all())
            old_team.delete(using=database)
        elif old_team:
            old_team.name = name
            old_team.save(using=database, update_fields=['name'])
            team = old_team
        elif team is None:
            team = Team.objects.using(database).create(name=name)
        group_name = 'Tech Support Agents' if name == 'Tech Support' else 'Operations Coordinators'
        group, _ = Group.objects.using(database).get_or_create(name=group_name)
        group.permissions.add(grants['team'], grants['user'])
        if name == 'Operations Team':
            group.permissions.add(grants['logentry'])
        team.groups.add(group)


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0005_required_first_and_last_names'),
        ('teams', '0002_team_description'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('admin', '0003_logentry_add_action_flag_choices'),
    ]

    operations = [migrations.RunPython(seed_named_teams_and_groups, migrations.RunPython.noop)]
