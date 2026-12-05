from django.db import models


class Team(models.Model):
    name = models.CharField(max_length=200, unique=True)
    description = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    groups = models.ManyToManyField('auth.Group', blank=True, related_name='teams')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name
