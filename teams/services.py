from django.contrib.auth import get_user_model
from config.access_logging import deny_access
from django.db import transaction

from .permissions import can_manage_membership
from .request_access import fresh_authorization
from .audit import membership_events, snapshot_actor


@transaction.atomic
def set_membership(*, actor, user, team):
    """Assign unassigned staff or remove own members; only superusers move teams."""
    User = get_user_model()
    if not actor.is_authenticated or not actor.pk:
        deny_access(actor=actor, operation='set_membership', target=user.pk, reason='authenticated_actor_required')
    actor = User.objects.select_for_update().get(pk=actor.pk)
    user = User.objects.select_for_update().get(pk=user.pk)
    with fresh_authorization():
        if not can_manage_membership(actor, user, team):
            deny_access(actor=actor, operation='set_membership', target=user.pk, reason='membership_not_authorized')
    audit_actor = snapshot_actor(actor)
    previous_team_id = user.team_id
    previous_lead = user.is_team_lead
    user.team = team
    user.full_clean()
    user.save(update_fields=['team'])
    membership_events(audit_actor, user, previous_team_id, previous_lead)
    return user
