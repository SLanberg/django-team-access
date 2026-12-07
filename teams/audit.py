"""Explicit human actions recorded as independent historical snapshots."""
from dataclasses import dataclass

from django.contrib.admin.utils import unquote
from config.access_logging import deny_access
from django.db import transaction
from django.template.response import TemplateResponse

from auditlog.models import LogEntry


EVENTS = (
    'CREATE', 'UPDATE', 'DEACTIVATE', 'LINK_GROUP', 'UNLINK_GROUP',
    'LIST_VIEW', 'ADD_MEMBER', 'REMOVE_MEMBER', 'ASSIGN_LEAD', 'REMOVE_LEAD', 'VIEW', 'ACTIVATE', 'DELETE', 'BLOCK', 'UNBLOCK', 'EXPORT',
)


@dataclass(frozen=True)
class ActorSnapshot:
    user_email: str
    team_name: str | None
    actor_id: int | None = None


def snapshot_actor(actor):
    if isinstance(actor, ActorSnapshot):
        return actor
    return ActorSnapshot(actor.email, actor.team.name if actor.team_id else None, actor.pk)


def actor_for_request(request):
    if not hasattr(request, 'audit_actor'):
        request.audit_actor = snapshot_actor(request.user)
    return request.audit_actor


def record(actor, obj, event, *, object_label=None, **details):
    if event not in EVENTS:
        raise ValueError(f'Unsupported audit event: {event}')
    actor = snapshot_actor(actor)
    return LogEntry.objects.create(
        actor_id=actor.actor_id, user_email=actor.user_email, team_name=actor.team_name, action=event,
        object_id=str(obj.pk) if obj.pk is not None else None,
        object_repr=(str(obj) if object_label is None else object_label)[:200],
        changes={'object_type': obj._meta.concrete_model._meta.label_lower, **details},
    )


def membership_events(actor, user, previous_team_id, previous_lead, *, created=False):
    """One event per membership transition, including both sides of a transfer."""
    from accounts.team_history import record_membership_change

    record_membership_change(user, previous_team_id, previous_lead, created=created)
    if previous_team_id != user.team_id:
        if previous_team_id is not None:
            record(actor, user, 'REMOVE_MEMBER', team_id=previous_team_id)
        if user.team_id is not None:
            record(actor, user, 'ADD_MEMBER', team_id=user.team_id)
    if previous_lead != user.is_team_lead:
        record(actor, user, 'ASSIGN_LEAD' if user.is_team_lead else 'REMOVE_LEAD',
               team_id=user.team_id if user.is_team_lead else previous_team_id)


class ExplicitLogAdminMixin:
    """Authorized object history; specialized handlers take precedence over generic events."""
    audit_handles_create = False
    audit_handles_update = False

    @transaction.atomic
    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context=extra_context)
        if request.method == 'GET' and response.status_code == 200 and self.model is not LogEntry:
            context = getattr(response, 'context_data', None) or {}
            changelist = context.get('cl')
            if changelist is not None:
                response.render()
                actor = actor_for_request(request)
                LogEntry.objects.create(
                    actor_id=actor.actor_id, user_email=actor.user_email,
                    team_name=actor.team_name, action='LIST_VIEW', object_id=None,
                    object_repr=str(self.opts.verbose_name_plural)[:200],
                    changes={
                        'object_type': self.opts.concrete_model._meta.label_lower,
                        'search_used': bool(changelist.query),
                        'filter_names': sorted({
                            name for spec in changelist.filter_specs
                            for name in spec.used_parameters
                        }),
                        'rows_displayed': len(changelist.result_list),
                    },
                )
        return response

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        # Freeze identity before editing the actor's email, membership, or team name.
        actor_for_request(request)
        return super().changeform_view(request, object_id, form_url, extra_context)

    def log_addition(self, request, obj, message):
        if not self.audit_handles_create:
            record(actor_for_request(request), obj, 'CREATE')

    def log_change(self, request, obj, message):
        if not self.audit_handles_update and message:
            record(actor_for_request(request), obj, 'UPDATE', changes=message)

    def log_deletions(self, request, queryset):
        # Django invokes this before deletion, outside a transaction for bulk actions.
        # Record within delete_model/delete_queryset so failed deletions roll back logs.
        pass

    @transaction.atomic
    def delete_model(self, request, obj):
        record(actor_for_request(request), obj, 'DELETE')
        return super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        actor = actor_for_request(request)
        for obj in queryset:
            record(actor, obj, 'DELETE')
        return super().delete_queryset(request, queryset)

    @transaction.atomic
    def change_view(self, request, object_id, form_url='', extra_context=None):
        response = super().change_view(request, object_id, form_url, extra_context)
        if request.method == 'GET' and response.status_code == 200:
            obj = response.context_data.get('original')
            # Browsing the audit trail must not generate another audit entry.
            if obj and not isinstance(obj, LogEntry):
                # Rendering failures are failed reads, not VIEW events.
                response.render()
                record(actor_for_request(request), obj, 'VIEW')
        return response

    def history_view(self, request, object_id, extra_context=None):
        """Use permanent snapshots for the existing object's History link, too."""
        obj = self.get_object(request, unquote(object_id))
        if obj is None:
            return self._get_obj_does_not_exist_redirect(request, self.opts, object_id)
        if not self.has_view_or_change_permission(request, obj):
            deny_access(request=request, target=obj.pk, reason='view_permission_required')
        entries = LogEntry.objects.filter(
            object_id=str(obj.pk), changes__object_type=self.opts.concrete_model._meta.label_lower,
        ).order_by('created_at', 'pk')
        paginator = self.get_paginator(request, entries, 100)
        page_obj = paginator.get_page(request.GET.get('p', 1))
        context = {
            **self.admin_site.each_context(request),
            'title': f'Change history: {obj}', 'subtitle': None,
            'object': obj, 'opts': self.opts,
            'module_name': str(self.opts.verbose_name_plural).capitalize(),
            'action_list': page_obj,
            'page_range': paginator.get_elided_page_range(page_obj.number),
            'page_var': 'p', 'pagination_required': paginator.count > 100,
            'preserved_filters': self.get_preserved_filters(request),
            **(extra_context or {}),
        }
        request.current_app = self.admin_site.name
        return TemplateResponse(request, 'admin/auditlog/object_history.html', context)
