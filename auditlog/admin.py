import json

from django.contrib import admin
from config.access_logging import deny_access
from django.http import HttpResponse, HttpResponseBadRequest
from .exports import write_export

from teams.permissions import is_authorized_superuser
from teams.audit import ExplicitLogAdminMixin, actor_for_request
from .models import LogEntry
from .filters import ActivityFilters, filter_dates, filter_context


@admin.register(LogEntry)
class ActionHistoryAdmin(ExplicitLogAdminMixin, admin.ModelAdmin):
    change_list_template = 'admin/auditlog/change_list.html'
    list_display = ('log_id', 'created_at', 'actor_id', 'user_email', 'team_name', 'action', 'object_type', 'object_repr')
    list_filter = (ActivityFilters,)
    show_facets = admin.ShowFacets.NEVER
    search_fields = ('=id', '=actor_id', 'user_email', 'team_name', 'object_repr', 'object_id')
    ordering = ('-created_at', '-pk')
    fields = ('log_id', 'created_at', 'actor_id', 'user_email', 'team_name', 'action', 'object_type',
              'object_id', 'object_repr', 'details')
    readonly_fields = fields

    @admin.display(description='Log ID', ordering='id')
    def log_id(self, obj):
        return obj.pk

    @admin.display(description='Object type')
    def object_type(self, obj):
        return obj.object_type

    @admin.display(description='Changes')
    def details(self, obj):
        return json.dumps(obj.changes, indent=2, ensure_ascii=False)

    def has_module_permission(self, request):
        return is_authorized_superuser(request.user)

    def has_view_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            deny_access(request=request, target='auditlog.logentry', reason='superuser_required')
        try:
            filter_dates(LogEntry.objects.none(), request.GET)
        except ValueError as exc:
            return HttpResponseBadRequest(str(exc))
        format = request.GET.get('export')
        if format:
            if format not in ('json', 'csv'):
                return HttpResponseBadRequest('Format must be json or csv.')
            # Remove only the export selector; Django applies all search and list filters.
            request.GET = request.GET.copy()
            request.GET.pop('export')
            changelist = self.get_changelist_instance(request)
            response = HttpResponse(content_type='application/json' if format == 'json' else 'text/csv; charset=utf-8')
            response['Content-Disposition'] = f'attachment; filename="audit-history.{format}"'
            actor = actor_for_request(request)
            count = write_export(changelist.queryset, response, format)
            LogEntry.objects.create(
                actor_id=actor.actor_id, user_email=actor.user_email, team_name=actor.team_name, action='EXPORT',
                object_repr='Audit history',
                changes={'object_type': 'auditlog.logentry', 'format': format,
                         'row_count': count, 'filters': dict(request.GET.lists())},
            )
            return response
        return super().changelist_view(request, {**(extra_context or {}), **filter_context(request)})
