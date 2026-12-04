from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from teams.permissions import can_manage_membership
from teams.services import set_membership
from .forms import AccountChangeForm, AccountCreationForm
from .models import User


@admin.register(User)
class AccountAdmin(UserAdmin):
    form = AccountChangeForm
    add_form = AccountCreationForm
    list_display = ('id', 'email', 'first_name', 'last_name', 'team', 'is_team_lead', 'is_staff', 'is_active', 'is_blocked')
    list_filter = ('is_staff', 'is_active', 'is_blocked', 'is_team_lead', 'team')
    search_fields = ('email', 'first_name', 'last_name')
    ordering = ('email',)
    readonly_fields = ('id', 'created_at', 'last_login')
    filter_horizontal = ()
    fieldsets = (
        (None, {'fields': ('id', 'email', 'first_name', 'last_name', 'password')}),
        ('Status', {'fields': ('is_staff', 'is_active', 'is_blocked', 'is_superuser')}),
        ('Team', {'fields': ('team', 'is_team_lead')}),
        ('Dates', {'fields': ('created_at', 'last_login')}),
    )
    add_fieldsets = (
        (None, {'classes': ('wide',), 'fields': (
            'email', 'first_name', 'last_name', 'password1', 'password2', 'is_staff', 'is_active',
            'is_blocked', 'is_superuser', 'team', 'is_team_lead',
        )}),
    )

    @staticmethod
    def _is_lead(request):
        user = request.user
        return user.is_active and user.is_staff and user.is_team_lead and bool(user.team_id)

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
            return ((None, {'fields': ('email', 'first_name', 'last_name', 'team')}),)
        return super().get_fieldsets(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if not request.user.is_superuser:
            return ('email', 'first_name', 'last_name')
        return super().get_readonly_fields(request, obj)

    def get_list_filter(self, request):
        return self.list_filter if request.user.is_superuser else ()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'team' and not request.user.is_superuser:
            from teams.models import Team
            kwargs['queryset'] = Team.objects.filter(pk=request.user.team_id)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        if request.user.is_superuser:
            super().save_model(request, obj, form, change)
        else:
            set_membership(actor=request.user, user=obj, team=obj.team)

    def user_change_password(self, request, id, form_url=''):
        if not request.user.is_superuser:
            raise PermissionDenied('Only superusers may change another user’s password.')
        return super().user_change_password(request, id, form_url)
