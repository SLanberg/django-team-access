from django.db import migrations


def preserve_staff_group_permissions(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    database = schema_editor.connection.alias
    for user in User.objects.using(database).filter(is_staff=True).iterator():
        # Copy every grant, including team overlaps: future team changes must not
        # silently remove access that belonged to the individual before rollout.
        permission_ids = user.groups.using(database).values_list('permissions', flat=True)
        user.user_permissions.add(*(pk for pk in set(permission_ids) if pk is not None))
    # Keep legacy group links as historical data; the backend does not use them.


class Migration(migrations.Migration):
    dependencies = [('accounts', '0006_seed_named_teams_and_groups')]
    operations = [migrations.RunPython(preserve_staff_group_permissions, migrations.RunPython.noop)]
