from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin
from django.contrib.auth.models import Group
from django.db.models import Prefetch

from .models import Team


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'team_leads')
    search_fields = ('name',)
    filter_horizontal = ('groups',)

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
            request.user.is_staff and request.user.team_id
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
class SuperuserGroupAdmin(GroupAdmin):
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
