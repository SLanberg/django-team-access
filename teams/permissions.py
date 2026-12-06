from asgiref.sync import sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Permission
from django.db.models import Q

from .models import Team


def has_active_team(user):
    return bool(user.team_id and Team.objects.filter(pk=user.team_id, is_active=True).exists())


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
    """Combine team group permissions with personal staff permissions."""

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and not user.is_blocked

    def get_user_permissions(self, user_obj, obj=None):
        if (
            obj is not None or not user_obj.is_authenticated
            or not self.user_can_authenticate(user_obj) or not user_obj.is_staff
        ):
            return set()
        return {
            f'{app}.{code}' for app, code in user_obj.user_permissions.values_list(
                'content_type__app_label', 'codename'
            )
        }

    def get_group_permissions(self, user_obj, obj=None):
        if (
            obj is not None or not user_obj.is_authenticated
            or not self.user_can_authenticate(user_obj) or not user_obj.is_staff
        ):
            return set()
        if user_obj.is_superuser:
            permissions = Permission.objects.all()
        elif user_obj.team_id:
            permissions = Permission.objects.filter(
                group__teams__pk=user_obj.team_id, group__teams__is_active=True,
            )
        else:
            return set()
        return {
            f'{app}.{code}' for app, code in permissions.values_list(
                'content_type__app_label', 'codename'
            )
        }

    def get_all_permissions(self, user_obj, obj=None):
        # Read current assignments so removing a group takes effect immediately.
        return self.get_group_permissions(user_obj, obj) | self.get_user_permissions(user_obj, obj)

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
        matches = Q(is_staff=True) & (
            Q(team__is_active=True, team__groups__permissions__in=permissions)
            | Q(user_permissions__in=permissions)
        )
        if include_superusers:
            matches |= Q(is_superuser=True)
        queryset = User.objects.filter(matches, is_blocked=False)
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)
        return queryset.distinct()
