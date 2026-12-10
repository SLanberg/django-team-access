from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from config.access_logging import deny_access
from django.db.models import Q
from django.db import transaction
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.urls import path, reverse
from django.views.decorators.http import require_POST

from teams.permissions import (
    can_manage_membership, can_view_staff_directory, has_active_team, is_authorized_superuser,
)
from teams.services import set_membership
from teams.audit import ExplicitLogAdminMixin, actor_for_request, membership_events, record
from .blocking import can_set_blocked
from .forms import AccountChangeForm, AccountCreationForm
from .models import Customer, StaffMembership, User


class BlockingAdminMixin:
    change_form_template = 'admin/accounts/account_change_form.html'

    def blocking_urls(self):
        return [
            path('<int:object_id>/' + operation + '/',
                 self.admin_site.admin_view(require_POST(
                     lambda request, object_id, operation=operation:
                         self.blocking_operation(request, object_id, operation)
                 )), name=f'{self.opts.app_label}_{self.opts.model_name}_{operation}')
            for operation in ('block', 'unblock')
        ]

    def get_urls(self):
        return self.blocking_urls() + super().get_urls()

    def can_change_blocking(self, request, obj):
        return obj is not None and can_set_blocked(
            request.user, obj, 'unblock' if obj.is_blocked else 'block',
        )

    def blocking_readonly_fields(self, request, obj, fields):
        fields = tuple(field for field in fields if field != 'is_blocked')
        return fields if self.can_change_blocking(request, obj) else (*fields, 'is_blocked')

    def save_blocking(self, request, obj, previous):
        if previous is None or previous.is_blocked == obj.is_blocked:
            return
        actor = User.objects.select_for_update().get(pk=request.user.pk)
        operation = 'block' if obj.is_blocked else 'unblock'
        if not can_set_blocked(actor, previous, operation):
            deny_access(request=request, target=obj.pk, reason='target_not_authorized')
        record(actor_for_request(request), obj, operation.upper())

    @transaction.atomic
    def blocking_operation(self, request, object_id, operation):
        try:
            target = User.objects.select_for_update().get(pk=object_id)
        except User.DoesNotExist:
            raise Http404
        # Preserve the type boundaries of each back-office section.
        if self.opts.model_name == 'customer' and target.is_staff:
            raise Http404
        if self.opts.model_name == 'staffmembership' and not target.is_staff:
            raise Http404
        if self.opts.model_name == 'user' and not is_authorized_superuser(request.user):
            deny_access(request=request, target=target.pk, reason='superuser_required')
        actor = User.objects.select_for_update().get(pk=request.user.pk)
        if not can_set_blocked(actor, target, operation):
            deny_access(request=request, target=target.pk, reason='target_not_authorized')
        blocked = operation == 'block'
        if target.is_blocked != blocked:
            target.is_blocked = blocked
            target.save(update_fields=['is_blocked'])
            record(actor, target, 'BLOCK' if blocked else 'UNBLOCK')
        return HttpResponseRedirect(reverse(
            f'admin:{self.opts.app_label}_{self.opts.model_name}_changelist',
        ))


class AccountAdmin(BlockingAdminMixin, ExplicitLogAdminMixin, UserAdmin):
    audit_handles_update = True
    form = AccountChangeForm
    add_form = AccountCreationForm
    list_display = ('id', 'email', 'first_name', 'last_name', 'team', 'is_team_lead', 'is_staff', 'is_active', 'is_blocked')
    list_filter = ('is_staff', 'is_active', 'is_blocked', 'is_team_lead', 'team')
    search_fields = ('email', 'first_name', 'last_name')
    ordering = ('email',)
    readonly_fields = ('id', 'created_at', 'last_login', 'team_history', 'is_blocked')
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
        return (user.is_active and user.is_staff and not user.is_blocked
                and user.is_team_lead and has_active_team(user))

    def has_module_permission(self, request):
        return is_authorized_superuser(request.user) or self._is_lead(request)

    def has_view_permission(self, request, obj=None):
        if is_authorized_superuser(request.user):
            return True
        if not self._is_lead(request):
            return False
        return obj is None or (
            obj.is_staff and not obj.is_superuser
            and (obj.team_id == request.user.team_id or (obj.team_id is None and not obj.is_team_lead))
        )

    def has_change_permission(self, request, obj=None):
        if is_authorized_superuser(request.user):
            return True
        return self._is_lead(request) and (
            obj is None or can_manage_membership(request.user, obj, request.user.team)
        )

    def has_add_permission(self, request):
        return is_authorized_superuser(request.user)

    def has_delete_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def get_queryset(self, request):
        queryset = super().get_queryset(request).select_related('team')
        if is_authorized_superuser(request.user):
            return queryset
        if not self._is_lead(request):
            return queryset.none()
        return queryset.filter(is_staff=True, is_superuser=False).filter(
            Q(team_id=request.user.team_id) | Q(team__isnull=True, is_team_lead=False)
        )

    def get_fieldsets(self, request, obj=None):
        if not is_authorized_superuser(request.user):
            return (
                (None, {'fields': ('email', 'first_name', 'last_name')}),
                ('Team', {'fields': ('team', 'team_history')}),
            )
        return super().get_fieldsets(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if not is_authorized_superuser(request.user):
            return self.blocking_readonly_fields(
                request, obj, ('email', 'first_name', 'last_name', 'team_history'),
            )
        return self.blocking_readonly_fields(request, obj, super().get_readonly_fields(request, obj))

    def get_list_filter(self, request):
        return self.list_filter if is_authorized_superuser(request.user) else ()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'team' and not is_authorized_superuser(request.user):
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
        if is_authorized_superuser(request.user):
            previous = User.objects.select_for_update().get(pk=obj.pk) if change else None
            self.save_blocking(request, obj, previous)
            super().save_model(request, obj, form, change)
            membership_events(actor_for_request(request), obj, previous.team_id if previous else None,
                              previous.is_team_lead if previous else False, created=not change)
            if previous:
                is_staff_profile = previous.is_staff or obj.is_staff
                if is_staff_profile and previous.is_active != obj.is_active:
                    record(actor_for_request(request), obj, 'ACTIVATE' if obj.is_active else 'DEACTIVATE')
                changes = {
                    field: {'before': getattr(previous, field), 'after': getattr(obj, field)}
                    for field in ('email', 'first_name', 'last_name', 'is_staff', 'is_superuser')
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
        if not is_authorized_superuser(request.user):
            deny_access(request=request, target=id, reason='superuser_required')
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
        return is_authorized_superuser(request.user)

    def has_view_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def has_change_permission(self, request, obj=None):
        return is_authorized_superuser(request.user)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        return queryset if is_authorized_superuser(request.user) else queryset.none()


class StaffDirectoryScope(admin.SimpleListFilter):
    title = 'Staff view'
    parameter_name = 'scope'

    def lookups(self, request, model_admin):
        return [('mine', 'My Team')]

    def queryset(self, request, queryset):
        if self.value() == 'mine':
            return queryset.filter(team_id=request.user.team_id) if request.user.team_id else queryset.none()
        return queryset


@admin.register(StaffMembership)
class StaffMembershipAdmin(AccountAdmin):
    """Role-scoped staff creation and membership commands."""
    list_display = ('email', 'first_name', 'last_name', 'team', 'is_team_lead', 'is_blocked')
    actions = None
    change_list_template = 'admin/accounts/staffmembership/change_list.html'

    def has_module_permission(self, request):
        return can_view_staff_directory(request.user)

    def has_view_permission(self, request, obj=None):
        return can_view_staff_directory(request.user) and (
            obj is None or obj.is_staff and (is_authorized_superuser(request.user) or not obj.is_superuser)
        )

    def get_queryset(self, request):
        queryset = StaffMembership.objects.filter(is_staff=True).select_related('team')
        if not can_view_staff_directory(request.user):
            return queryset.none()
        return queryset if is_authorized_superuser(request.user) else queryset.filter(is_superuser=False)

    def get_list_filter(self, request):
        return (StaffDirectoryScope,)

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(request, extra_context={
            **(extra_context or {}),
            'title': 'My Team' if request.GET.get('scope') == 'mine' else 'All Staff',
        })

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return ((None, {'fields': (
                'email', 'first_name', 'last_name', 'password1', 'password2',
            )}),)
        return (
            (None, {'fields': ('email', 'first_name', 'last_name')}),
            ('Team', {'fields': ('team', 'team_history')}),
            ('Status', {'fields': ('is_blocked',)}),
        )

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        fields = ('email', 'first_name', 'last_name', 'team_history')
        if obj and not can_manage_membership(request.user, obj, request.user.team):
            fields += ('team',)
        return self.blocking_readonly_fields(request, obj, fields)

    def has_change_permission(self, request, obj=None):
        if (obj is not None and request.method == 'POST' and 'team' in request.POST
                and request.POST['team'] != str(obj.team_id or '')
                and not can_manage_membership(request.user, obj, request.user.team)):
            return False
        return super().has_change_permission(request, obj) or self.can_change_blocking(request, obj)

    def has_add_permission(self, request):
        return is_authorized_superuser(request.user) or self._is_lead(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if not change:
            obj.is_staff = True
            obj.is_active = True
            obj.is_superuser = False
            obj.is_team_lead = False
            obj.is_blocked = False
            obj.team = request.user.team
            obj.full_clean()
            obj.save()
            membership_events(actor_for_request(request), obj, None, False, created=True)
            return
        previous = User.objects.select_for_update().get(pk=obj.pk)
        self.save_blocking(request, obj, previous)
        if 'team' in form.changed_data:
            set_membership(actor=request.user, user=obj, team=obj.team)
        obj.save(update_fields=['is_blocked'])

    def get_urls(self):
        # UserAdmin's password route has a global name shared across registrations.
        # Membership pages must not register that credential-management route.
        return self.blocking_urls() + admin.ModelAdmin.get_urls(self)


@admin.register(Customer)
class CustomerAdmin(BlockingAdminMixin, ExplicitLogAdminMixin, admin.ModelAdmin):
    actions = None
    sortable_by = ()
    show_facets = admin.ShowFacets.NEVER
    show_full_result_count = False

    @staticmethod
    def _is_lead(request):
        user = request.user
        return (user.is_active and user.is_staff and not user.is_blocked
                and user.is_team_lead and has_active_team(user))

    def has_module_permission(self, request):
        return super().has_module_permission(request) or self._is_lead(request)

    def get_changelist(self, request, **kwargs):
        from .pagination import CustomerChangeList
        return CustomerChangeList

    change_form_template = 'admin/accounts/customer_change_form.html'
    readonly_fields = ('is_blocked',)

    def get_readonly_fields(self, request, obj=None):
        fields = () if obj is None or super().has_change_permission(request, obj) else tuple(
            field for field in self.fields if field != 'is_blocked'
        )
        return self.blocking_readonly_fields(request, obj, fields)

    def get_urls(self):
        return [path('<int:object_id>/export/',
                     self.admin_site.admin_view(require_POST(self.customer_export)),
                     name='accounts_customer_export')] + super().get_urls()

    def change_view(self, request, object_id, form_url='', extra_context=None):
        return super().change_view(request, object_id, form_url, {
            **(extra_context or {}),
            'customer_operations': ['export'] if request.user.has_perm('accounts.export_customer') else [],
        })

    @transaction.atomic
    def customer_export(self, request, object_id):
        if not request.user.has_perm('accounts.export_customer'):
            deny_access(request=request, target=object_id, reason='export_permission_required')
        try:
            customer = Customer.objects.select_for_update().get(
                pk=object_id, is_staff=False, is_superuser=False,
            )
        except Customer.DoesNotExist:
            raise Http404
        actor = actor_for_request(request)
        # Explicit allowlist: never serialize the model or credentials wholesale.
        payload = {
            'id': customer.pk, 'email': customer.email,
            'first_name': customer.first_name, 'last_name': customer.last_name,
            'is_active': customer.is_active, 'is_blocked': customer.is_blocked,
            'created_at': customer.created_at.isoformat(),
            'last_login': customer.last_login.isoformat() if customer.last_login else None,
        }
        response = JsonResponse(payload)
        response['Content-Disposition'] = f'attachment; filename="customer-{customer.pk}.json"'
        response['Cache-Control'] = 'no-store'
        record(actor, customer, 'EXPORT', object_label=f'Customer #{customer.pk}')
        return response

    # ModelAdmin deliberately supplies no password-change endpoint.
    fields = ('email', 'first_name', 'last_name', 'is_active', 'is_blocked')
    list_display = ('email', 'first_name', 'last_name', 'is_active', 'is_blocked')
    list_filter = ('is_active', 'is_blocked')
    search_fields = ('email', 'first_name', 'last_name')
    audit_handles_update = True

    def get_queryset(self, request):
        return super().get_queryset(request).filter(is_staff=False, is_superuser=False)

    def has_view_permission(self, request, obj=None):
        return (obj is None or not obj.is_staff and not obj.is_superuser) and (
            self._is_lead(request) or super().has_view_permission(request, obj) or any(
                request.user.has_perm(f'accounts.{operation}_customer')
                for operation in ('block', 'unblock', 'export')
            )
        )

    def has_change_permission(self, request, obj=None):
        return (obj is None or not obj.is_staff and not obj.is_superuser) and (
            super().has_change_permission(request, obj) or self.can_change_blocking(request, obj)
        )

    def has_delete_permission(self, request, obj=None):
        return (obj is None or not obj.is_staff and not obj.is_superuser) and super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        previous = User.objects.select_for_update().get(pk=obj.pk) if change else None
        if previous and (previous.is_staff or previous.is_superuser):
            deny_access(request=request, target=obj.pk, reason='customer_only')
        self.save_blocking(request, obj, previous)
        if not change:
            obj.set_unusable_password()
        super().save_model(request, obj, form, change)
        if previous:
            changes = {
                field: {'before': getattr(previous, field), 'after': getattr(obj, field)}
                for field in self.fields if field != 'is_blocked' and getattr(previous, field) != getattr(obj, field)
            }
            if changes:
                record(actor_for_request(request), obj, 'UPDATE', changes=changes)
