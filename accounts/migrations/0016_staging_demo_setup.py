from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('accounts', '0015_seed_staging_admin')]

    operations = [
        migrations.CreateModel(
            name='StagingDemoSetup',
            fields=[
                ('key', models.CharField(max_length=32, primary_key=True, serialize=False)),
                ('completed_at', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ],
        ),
    ]
