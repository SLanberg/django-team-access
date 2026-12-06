"""Target hierarchy shared by back-office buttons and POST commands."""
from teams.permissions import has_active_team


def can_set_blocked(actor, target, operation):
    if operation not in ('block', 'unblock'):
        return False
    if not actor.is_authenticated or not actor.is_active or actor.is_blocked or not actor.is_staff:
        return False
    if actor.is_superuser:
        return True
    if not has_active_team(actor) or target.is_superuser:
        return False
    if target.is_staff:
        return (actor.is_team_lead and not target.is_team_lead
                and actor.has_perm(f'accounts.{operation}_staffmembership'))
    return actor.has_perm(f'accounts.{operation}_customer')
