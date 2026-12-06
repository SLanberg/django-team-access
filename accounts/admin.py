from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.db import transaction

from teams.permissions import can_manage_membership, has_active_team
from teams.services import set_membership
from teams.audit import ExplicitLogAdminMixin, actor_for_request, membership_events, record
from .forms import AccountChangeForm, AccountCreationForm
from .models import Customer, StaffMembership, User


class AccountAdmin(ExplicitLogAdminMixin, UserAdmin):
    audit_handles_update = True
    form = AccountChangeForm
    add_form = AccountCreationForm
    list_display = ('id', 'email', 'first_name', 'last_name', 'team', 'is_team_lead', 'is_staff', 'is_active', 'is_blocked')
    list_filter = ('is_staff', 'is_active', 'is_blocked', 'is_team_lead', 'team')
    search_fields = ('email', 'first_name', 'last_name')
    ordering = ('email',)
    readonly_fields = ('id', 'created_at', 'last_login', 'team_history')
    filter_horizontal = ()
    fieldsets = (
        (None, {'fields': ('id', 'email', 'first_name', 'last_name', 'password')}),
        ('Status', {'fields': ('is_staff', 'is_active', 'is_blocked', 'is_superuser')}),
        ('Team', {'fields': ('team', 'is_team_lead', 'team_history')}),
        ('Dates', {'fields': ('created_at', 'last_login')}),
    )
    add_fieldsets = (
        (None, {'classes': ('wide',), 'fields': (
            'email', 'first_name', 'last_name', 'password1', 'password2', 'is_staff', 'is_active',
            'is_blocked', 'is_superuser', 'team', 'is_team_lead',
        )}),
    )

    class Media:
        css = {'all': ('accounts/css/team_history.css',)}

    @staticmethod
    def _is_lead(request):
        user = request.user
        return user.is_active and user.is_staff and user.is_team_lead and has_active_team(user)

    def has_module_permission(self, request):
        return request.user.is_superuser or self._is_lead(request)

    def has_view_permission(self, request, obj=None):
        if request.user.is_superuser:
            return True
        if not self._is_lead(request):
            return False
        return obj is None or (
            obj.is_staff and not obj.is_superuser
            and (obj.team_id == request.user.team_id or (obj.team_id is None and not obj.is_team_lead))
        )

    def has_change_permission(self, request, obj=None):
        if request.user.is_superuser:
            return True
        return self._is_lead(request) and (
            obj is None or can_manage_membership(request.user, obj, request.user.team)
        )

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def get_queryset(self, request):
        queryset = super().get_queryset(request).select_related('team')
        if request.user.is_superuser:
            return queryset
        if not self._is_lead(request):
            return queryset.none()
        return queryset.filter(is_staff=True, is_superuser=False).filter(
            Q(team_id=request.user.team_id) | Q(team__isnull=True, is_team_lead=False)
        )

    def get_fieldsets(self, request, obj=None):
        if not request.user.is_superuser:
            return (
                (None, {'fields': ('email', 'first_name', 'last_name')}),
                ('Team', {'fields': ('team', 'team_history')}),
            )
        return super().get_fieldsets(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if not request.user.is_superuser:
            return ('email', 'first_name', 'last_name', 'team_history')
        return super().get_readonly_fields(request, obj)

    def get_list_filter(self, request):
        return self.list_filter if request.user.is_superuser else ()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'team' and not request.user.is_superuser:
            from teams.models import Team
            kwargs['queryset'] = Team.objects.filter(pk=request.user.team_id)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description='')
    def team_history(self, obj):
        from django.template.loader import render_to_string
        from .models import TeamMembershipHistory

        if not obj or not obj.pk:
            return 'Team history is available after saving.'
        return render_to_string('admin/accounts/team_history.html', {
            'profile': obj,
            'movements': TeamMembershipHistory.objects.filter(user_id=obj.pk),
        })

    def save_model(self, request, obj, form, change):
        if request.user.is_superuser:
            previous = User.objects.select_for_update().get(pk=obj.pk) if change else None
            super().save_model(request, obj, form, change)
            membership_events(actor_for_request(request), obj, previous.team_id if previous else None,
                              previous.is_team_lead if previous else False, created=not change)
            if previous:
                is_staff_profile = previous.is_staff or obj.is_staff
                if is_staff_profile and previous.is_active != obj.is_active:
                    record(actor_for_request(request), obj, 'ACTIVATE' if obj.is_active else 'DEACTIVATE')
                changes = {
                    field: {'before': getattr(previous, field), 'after': getattr(obj, field)}
                    for field in ('email', 'first_name', 'last_name', 'is_staff', 'is_superuser', 'is_blocked')
                    if getattr(previous, field) != getattr(obj, field)
                }
                if not is_staff_profile and previous.is_active != obj.is_active:
                    changes['is_active'] = {'before': previous.is_active, 'after': obj.is_active}
                # Password contents must never enter the audit log.
                if previous.password != obj.password:
                    changes['password'] = {'changed': True}
                if changes:
                    record(actor_for_request(request), obj, 'UPDATE', changes=changes)
        else:
            set_membership(actor=request.user, user=obj, team=obj.team)

    @transaction.atomic
    def user_change_password(self, request, id, form_url=''):
        if not request.user.is_superuser:
            raise PermissionDenied('Only superusers may change another user’s password.')
        obj = self.get_object(request, id)
        actor_for_request(request)
        old_password = obj.password if obj else None
        response = super().user_change_password(request, id, form_url)
        if request.method == 'POST' and response.status_code == 302 and obj:
            obj.refresh_from_db()
            if old_password != obj.password:
                record(actor_for_request(request), obj, 'UPDATE', changes={'password': {'changed': True}})
        return response


@admin.register(User)
class SuperuserAccountAdmin(AccountAdmin):
    """The unrestricted identity editor never consumes team permission grants."""
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        return queryset if request.user.is_superuser else queryset.none()


@admin.register(StaffMembership)
class StaffMembershipAdmin(AccountAdmin):
    """Role-scoped membership commands; no identity or credential editing."""
    list_display = ('email', 'first_name', 'last_name', 'team', 'is_team_lead')
    actions = None

    def get_queryset(self, request):
        return super().get_queryset(request).filter(is_staff=True)

    def get_fieldsets(self, request, obj=None):
        return (
            (None, {'fields': ('email', 'first_name', 'last_name')}),
            ('Team', {'fields': ('team', 'team_history')}),
        )

    def get_readonly_fields(self, request, obj=None):
        return ('email', 'first_name', 'last_name', 'team_history')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        set_membership(actor=request.user, user=obj, team=obj.team)

    def get_urls(self):
        # UserAdmin's password route has a global name shared across registrations.
        # Membership pages must not register that credential-management route.
        return admin.ModelAdmin.get_urls(self)


@admin.register(Customer)
class CustomerAdmin(ExplicitLogAdminMixin, admin.ModelAdmin):
    # ModelAdmin deliberately supplies no password-change endpoint.
    fields = ('email', 'first_name', 'last_name', 'is_active', 'is_blocked')
    list_display = ('email', 'first_name', 'last_name', 'is_active', 'is_blocked')
    list_filter = ('is_active', 'is_blocked')
    search_fields = ('email', 'first_name', 'last_name')
    audit_handles_update = True

    def get_queryset(self, request):
        return super().get_queryset(request).filter(is_staff=False, is_superuser=False)

    def has_view_permission(self, request, obj=None):
        return (obj is None or not obj.is_staff and not obj.is_superuser) and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return (obj is None or not obj.is_staff and not obj.is_superuser) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return (obj is None or not obj.is_staff and not obj.is_superuser) and super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        previous = User.objects.select_for_update().get(pk=obj.pk) if change else None
        if previous and (previous.is_staff or previous.is_superuser):
            raise PermissionDenied
        if not change:
            obj.set_unusable_password()
        super().save_model(request, obj, form, change)
        if previous:
            changes = {
                field: {'before': getattr(previous, field), 'after': getattr(obj, field)}
                for field in self.fields if getattr(previous, field) != getattr(obj, field)
            }
            if changes:
                record(actor_for_request(request), obj, 'UPDATE', changes=changes)
