from django.conf import settings
from django.db import migrations, models


def split_names(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    for user in User.objects.using(schema_editor.connection.alias).all().iterator():
        name = user.name.strip()
        if settings.APP_ENV == 'staging' and user.email.lower() == 'narrator@fightclub.example':
            name = 'Edward Norton'
        elif settings.APP_ENV == 'staging' and user.email.lower() == 'lou@fightclub.example':
            name = 'Raymond Hessel'
        parts = name.split(maxsplit=1)
        user.first_name = parts[0] if parts else 'Unknown'
        user.last_name = parts[1] if len(parts) > 1 else 'Unknown'
        user.save(using=schema_editor.connection.alias, update_fields=['first_name', 'last_name'])


class Migration(migrations.Migration):
    dependencies = [('accounts', '0004_narrator_leads_team_b')]

    operations = [
        migrations.AddField('user', 'first_name', models.CharField(max_length=200, default=''), preserve_default=False),
        migrations.AddField('user', 'last_name', models.CharField(max_length=200, default=''), preserve_default=False),
        migrations.RunPython(split_names),
        migrations.RemoveField('user', 'name'),
        migrations.AddConstraint('user', models.CheckConstraint(condition=~models.Q(first_name=''), name='user_first_name_required')),
        migrations.AddConstraint('user', models.CheckConstraint(condition=~models.Q(last_name=''), name='user_last_name_required')),
    ]
