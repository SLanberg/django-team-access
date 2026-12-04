from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction

from .permissions import can_manage_membership


@transaction.atomic
def set_membership(*, actor, user, team):
    """Assign unassigned staff or remove own members; only superusers move teams."""
    User = get_user_model()
    if not actor.is_authenticated or not actor.pk:
        raise PermissionDenied('You cannot manage team membership.')
    actor = User.objects.select_for_update().get(pk=actor.pk)
    user = User.objects.select_for_update().get(pk=user.pk)
    if not can_manage_membership(actor, user, team):
        raise PermissionDenied('You can only manage ordinary members of your own team.')
    user.team = team
    user.full_clean()
    user.save(update_fields=['team'])
    return user
