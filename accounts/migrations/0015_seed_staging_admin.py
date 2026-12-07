from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations


def seed_staging_admin(apps, schema_editor):
    if settings.APP_ENV != 'staging':
        return
    User = apps.get_model('accounts', 'User')
    User.objects.using(schema_editor.connection.alias).get_or_create(
        email__iexact='admin@example.com',
        defaults={
            'email': 'admin@example.com',
            'first_name': 'Staging',
            'last_name': 'Admin',
            'password': make_password('admin'),
            'is_active': True,
            'is_staff': True,
            'is_superuser': True,
        },
    )


class Migration(migrations.Migration):
    dependencies = [('accounts', '0014_user_customer_email_idx')]

    operations = [
        migrations.RunPython(seed_staging_admin, migrations.RunPython.noop),
    ]
