from django.db import models
from django.utils import timezone


class LogEntry(models.Model):
    """Historical values only: no relationships to mutable application records."""
    actor_id = models.PositiveBigIntegerField(null=True, blank=True, db_index=True)
    user_email = models.CharField(max_length=254)
    team_name = models.CharField(max_length=200, null=True, blank=True)
    action = models.CharField(max_length=32, db_index=True)
    object_repr = models.CharField(max_length=200)
    object_id = models.CharField(max_length=255, null=True, blank=True)
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, editable=False, db_index=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        verbose_name = 'log entry'
        verbose_name_plural = 'log entries'

    @property
    def object_type(self):
        return self.changes.get('object_type', 'Not recorded')

    def __str__(self):
        return f'{self.action}: {self.object_repr}'
