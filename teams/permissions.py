from asgiref.sync import sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission
from django.db.models import Q

from .models import Team
from .request_access import cached


def is_authorized_superuser(user):
    """Anonymous visitors have no superuser authorization property."""
    return getattr(user, 'is_authorized_superuser', False)


def has_active_team(user):
    return cached(('active_team', user.pk), lambda: bool(
        user.pk and Team.objects.filter(members__pk=user.pk, is_active=True).exists()
    ))


def can_view_staff_directory(user):
    return bool(
        user.is_authenticated and user.is_active and user.is_staff and not user.is_blocked
        and (user.is_superuser or not user.team_id or has_active_team(user))
    )


def can_manage_membership(actor, user, team):
    if not actor.is_authenticated or not actor.is_active or actor.is_blocked:
        return False
    if actor.is_superuser:
        return True
    return bool(
        actor.is_staff and actor.is_team_lead and has_active_team(actor)
        and user.is_staff and not user.is_superuser and not user.is_team_lead
        and user.pk != actor.pk
        and user.team_id in (None, actor.team_id)
        and (team is None or team.pk == actor.team_id)
    )


class TeamPermissionBackend(ModelBackend):
    """Authorize staff exclusively through their active team groups."""

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and not user.is_blocked

    def get_user_permissions(self, user_obj, obj=None):
        # Legacy personal grants are retained only in the rollout snapshot.
        return set()

    def get_group_permissions(self, user_obj, obj=None):
        if (
            obj is not None or not user_obj.is_authenticated
            or not self.user_can_authenticate(user_obj) or not user_obj.is_staff
        ):
            return set()
        return cached(
            ('permissions', user_obj.pk, user_obj.is_superuser),
            lambda: self._load_group_permissions(user_obj),
        )

    def _load_group_permissions(self, user_obj):
        if user_obj.is_superuser:
            permissions = Permission.objects.all()
        else:
            permissions = Permission.objects.filter(
                group__teams__members__pk=user_obj.pk, group__teams__is_active=True,
            )
        return {
            f'{app}.{code}' for app, code in permissions.values_list(
                'content_type__app_label', 'codename'
            )
        }

    def get_all_permissions(self, user_obj, obj=None):
        # Outside safe requests, always read current assignments.
        return self.get_group_permissions(user_obj, obj)

    async def aget_user_permissions(self, user_obj, obj=None):
        return await sync_to_async(self.get_user_permissions)(user_obj, obj)

    async def aget_group_permissions(self, user_obj, obj=None):
        return await sync_to_async(self.get_group_permissions)(user_obj, obj)

    async def aget_all_permissions(self, user_obj, obj=None):
        return await sync_to_async(self.get_all_permissions)(user_obj, obj)

    def with_perm(self, perm, is_active=True, include_superusers=True, obj=None):
        User = get_user_model()
        if isinstance(perm, str):
            try:
                app_label, codename = perm.split('.')
            except ValueError:
                raise ValueError('Permission must be app_label.permission_codename.') from None
            permissions = Permission.objects.filter(
                content_type__app_label=app_label, codename=codename,
            )
        elif isinstance(perm, Permission):
            permissions = Permission.objects.filter(pk=perm.pk)
        else:
            raise TypeError('Permission must be a string or Permission instance.')
        if obj is not None:
            return User.objects.none()
        matches = Q(is_staff=True, team__is_active=True, team__groups__permissions__in=permissions)
        if include_superusers:
            matches |= Q(is_superuser=True)
        queryset = User.objects.filter(matches, is_blocked=False)
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)
        return queryset.distinct()
