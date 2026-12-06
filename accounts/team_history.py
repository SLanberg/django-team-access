"""Membership snapshots, independent of mutable team names and audit actors."""
from .models import TeamMembershipHistory


def snapshot_membership(user, *, team_id=None, team_name=None, is_lead=None, kind='change'):
    return TeamMembershipHistory.objects.create(
        user_id=user.pk, user_label=user.email, team_id=team_id,
        team_name=team_name, is_lead=is_lead, kind=kind,
    )


def record_membership_change(user, previous_team_id, previous_lead, *, created=False):
    from teams.models import Team

    changed = (previous_team_id, previous_lead) != (user.team_id, user.is_team_lead)
    if not changed and not created:
        return
    if not created and not TeamMembershipHistory.objects.filter(user_id=user.pk).exists():
        snapshot_membership(
            user, team_id=previous_team_id,
            team_name=Team.objects.filter(pk=previous_team_id).values_list('name', flat=True).first(),
            is_lead=previous_lead, kind='baseline',
        )
    snapshot_membership(
        user, team_id=user.team_id, team_name=user.team.name if user.team_id else None,
        is_lead=user.is_team_lead,
    )
