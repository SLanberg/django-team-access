from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin
from django.contrib.auth.models import Group
from django.db.models import Prefetch

from .models import Team
from .permissions import has_active_team
from .audit import ExplicitLogAdminMixin, actor_for_request, record


@admin.register(Team)
class TeamAdmin(ExplicitLogAdminMixin, admin.ModelAdmin):
    audit_handles_create = True
    audit_handles_update = True
    list_display = ('id', 'name', 'team_leads', 'is_active')
    search_fields = ('name',)
    filter_horizontal = ('groups',)

    def save_model(self, request, obj, form, change):
        previous = Team.objects.select_for_update().get(pk=obj.pk) if change else None
        form.audit_previous_team = previous
        form.audit_previous_groups = set(previous.groups.values_list('pk', flat=True)) if previous else set()
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
        previous = form.audit_previous_team
        if previous is None:
            record(actor_for_request(request), obj, 'CREATE')
        else:
            changes = {
                field: {'before': getattr(previous, field), 'after': getattr(obj, field)}
                for field in ('name', 'description')
                if getattr(previous, field) != getattr(obj, field)
            }
            if not previous.is_active and obj.is_active:
                changes['is_active'] = {'before': False, 'after': True}
            if changes:
                record(actor_for_request(request), obj, 'UPDATE', changes=changes)
            if previous.is_active and not obj.is_active:
                record(actor_for_request(request), obj, 'DEACTIVATE')
        current_groups = set(obj.groups.values_list('pk', flat=True))
        for group_id in sorted(current_groups - form.audit_previous_groups):
            record(actor_for_request(request), obj, 'LINK_GROUP', group_id=group_id)
        for group_id in sorted(form.audit_previous_groups - current_groups):
            record(actor_for_request(request), obj, 'UNLINK_GROUP', group_id=group_id)

    def get_queryset(self, request):
        queryset = super().get_queryset(request).prefetch_related(
            Prefetch(
                'members',
                queryset=get_user_model().objects.filter(is_team_lead=True),
                to_attr='admin_team_leads',
            )
        )
        return queryset if request.user.is_superuser else queryset.filter(pk=request.user.team_id)

    @admin.display(description='Team lead')
    def team_leads(self, obj):
        return ', '.join(
            f'{lead.get_full_name()} ({lead.email})' for lead in obj.admin_team_leads
        ) or None

    def has_view_permission(self, request, obj=None):
        if request.user.is_superuser:
            return True
        return bool(
            request.user.is_staff and has_active_team(request.user)
            and (request.user.is_team_lead or request.user.has_perm('teams.view_team'))
            and (obj is None or obj.pk == request.user.team_id)
        )

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


admin.site.unregister(Group)


@admin.register(Group)
class SuperuserGroupAdmin(ExplicitLogAdminMixin, GroupAdmin):
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
