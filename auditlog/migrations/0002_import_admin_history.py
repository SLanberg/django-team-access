"""Preserve legacy records without inventing historical actor identity."""
import json

from django.db import migrations


def import_history(apps, schema_editor):
    LegacyEntry = apps.get_model('admin', 'LogEntry')
    LogEntry = apps.get_model('auditlog', 'LogEntry')
    database = schema_editor.connection.alias
    pending = []
    for old in LegacyEntry.objects.using(database).select_related('user', 'content_type').iterator(chunk_size=500):
        event = {1: 'CREATE', 2: 'UPDATE', 3: 'DELETE'}.get(old.action_flag, 'LEGACY')
        details = {}
        try:
            messages = json.loads(old.change_message)
        except (ValueError, TypeError):
            messages = []
        if isinstance(messages, list):
            for message in messages:
                if isinstance(message, dict) and isinstance(message.get('event'), str):
                    event = message['event']
                    if isinstance(message.get('details'), dict):
                        details = message['details']
                    break
        object_type = (
            f'{old.content_type.app_label}.{old.content_type.model}'
            if old.content_type_id else 'Not recorded'
        )
        if object_type == 'admin.logentry':
            object_type = 'auditlog.logentry'
        pending.append(LogEntry(
            pk=old.pk, user_email='Not recorded', team_name=None, action=event,
            object_repr=old.object_repr, object_id=old.object_id, created_at=old.action_time,
            changes={
                **details, 'object_type': object_type,
                'legacy': {
                    'source': 'django_admin_log', 'source_id': old.pk,
                    'actor_email_at_import': old.user.email,
                    'identity_note': 'Historical actor email and team were not recorded.',
                    'original_message': old.change_message,
                },
            },
        ))
        if len(pending) >= 500:
            LogEntry.objects.using(database).bulk_create(pending)
            pending.clear()
    if pending:
        LogEntry.objects.using(database).bulk_create(pending)


class Migration(migrations.Migration):
    dependencies = [
        ('auditlog', '0001_initial'),
        ('admin', '0003_logentry_add_action_flag_choices'),
    ]

    # Intentionally irreversible: rolling back must never discard historical records.
    operations = [migrations.RunPython(import_history)]
