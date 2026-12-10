from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin
from django.contrib.auth.models import Group
from django.db.models import Prefetch
from django.urls import reverse
from django.utils.html import format_html_join

from .models import Team
from .permissions import can_view_staff_directory, is_authorized_superuser
from .audit import ExplicitLogAdminMixin, actor_for_request, record


@admin.register(Team)
class TeamAdmin(ExplicitLogAdminMixin, admin.ModelAdmin):
    audit_handles_create = True
    audit_handles_update = True
    list_display = ('id', 'name', 'team_leads', 'is_active')
    search_fields = ('name',)
    filter_horizontal = ('groups',)
    readonly_fields = ('team_members',)

    @admin.display(description='Team members')
    def team_members(self, obj):
        if not obj or not obj.pk:
            return None
        return format_html_join(
            '', '<div><a href="{}">{}</a></div>',
            ((reverse('admin:accounts_staffmembership_change', args=[member.pk]), member.email)
             for member in obj.members.filter(is_staff=True, is_superuser=False).order_by('email')),
        ) or 'No members.'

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
        return queryset

    @admin.display(description='Team lead')
    def team_leads(self, obj):
        return ', '.join(
            f'{lead.get_full_name()} ({lead.email})' for lead in obj.admin_team_leads
        ) or None

    def has_view_permission(self, request, obj=None):
        if is_authorized_superuser(request.user):
            return True
        return can_view_staff_directory(request.user)

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_add_permission(self, request):
        return is_authorized_superuser(request.user)

    def has_change_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def has_delete_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)


admin.site.unregister(Group)


@admin.register(Group)
class SuperuserGroupAdmin(ExplicitLogAdminMixin, GroupAdmin):
    def has_module_permission(self, request):
        return is_authorized_superuser(request.user)

    def has_view_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def has_add_permission(self, request):
        return is_authorized_superuser(request.user)

    def has_change_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def has_delete_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)
