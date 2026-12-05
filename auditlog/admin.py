import json

from django.contrib import admin

from teams.audit import ExplicitLogAdminMixin
from .models import LogEntry


@admin.register(LogEntry)
class ActionHistoryAdmin(ExplicitLogAdminMixin, admin.ModelAdmin):
    list_display = ('created_at', 'user_email', 'team_name', 'action', 'object_type', 'object_repr')
    list_filter = ('action', 'created_at', 'team_name')
    search_fields = ('user_email', 'team_name', 'object_repr', 'object_id')
    ordering = ('-created_at', '-pk')
    fields = ('created_at', 'user_email', 'team_name', 'action', 'object_type',
              'object_id', 'object_repr', 'details')
    readonly_fields = fields

    @admin.display(description='Object type')
    def object_type(self, obj):
        return obj.object_type

    @admin.display(description='Changes')
    def details(self, obj):
        return json.dumps(obj.changes, indent=2, ensure_ascii=False)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
