"""Human-readable controls over permanent audit snapshots."""
from datetime import timedelta
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.utils import timezone
from .exports import filter_period
from .models import LogEntry

ACTIONS = {
    'BLOCK': 'Blocked', 'UNBLOCK': 'Unblocked', 'EXPORT': 'Exported', 'VIEW': 'Viewed', 'CREATE': 'Created', 'UPDATE': 'Updated', 'DELETE': 'Deleted',
    'ACTIVATE': 'Activated', 'DEACTIVATE': 'Deactivated', 'ADD_MEMBER': 'Added a member',
    'REMOVE_MEMBER': 'Removed a member', 'ASSIGN_LEAD': 'Assigned a team lead',
    'REMOVE_LEAD': 'Removed a team lead', 'LINK_GROUP': 'Linked a permission group',
    'UNLINK_GROUP': 'Unlinked a permission group',
}
CATEGORIES = {'accounts.user': 'People', 'teams.team': 'Teams',
              'auth.group': 'Permission groups', 'auditlog.logentry': 'Activity entries'}
PARAMETERS = ['staff_email', 'action', 'exclude_action', 'date_range', 'start_date', 'end_date',
              'team_name', 'object_type', 'log_id',
              'created_at__gte', 'created_at__lt', 'team_name__exact', 'team_name__isnull']
DATE_CHOICES = [('', 'Any time'), ('today', 'Today'), ('week', 'Last 7 days'),
                ('month', 'This month'), ('custom', 'Custom range')]


def filter_dates(queryset, params):
    preset = params.get('date_range', '')
    today = timezone.now().date()
    if preset in ('today', 'week', 'month'):
        start = today if preset == 'today' else today - timedelta(days=6) if preset == 'week' else today.replace(day=1)
        return filter_period(queryset, start.isoformat(), today.isoformat())
    if preset not in ('', 'custom'):
        raise ValueError('Choose a valid date range.')
    return filter_period(queryset, params.get('start_date'), params.get('end_date'))


class ActivityFilters(admin.ListFilter):
    title = 'Filter activity'
    template = 'admin/auditlog/export_filters.html'

    def __init__(self, request, params, model, model_admin):
        super().__init__(request, params, model, model_admin)
        for name in PARAMETERS:
            if name in params:
                self.used_parameters[name] = params.pop(name)[-1]

    def has_output(self):
        return True

    def choices(self, changelist):
        return ()

    def expected_parameters(self):
        return PARAMETERS

    def queryset(self, request, queryset):
        values = request.GET
        for param, lookup in [('staff_email', 'user_email__iexact'), ('action', 'action'),
                              ('team_name', 'team_name'), ('object_type', 'changes__object_type'),
                              ('created_at__gte', 'created_at__gte'), ('created_at__lt', 'created_at__lt'),
                              ('team_name__exact', 'team_name'), ('team_name__isnull', 'team_name__isnull')]:
            if values.get(param):
                value = values[param] == 'True' if param == 'team_name__isnull' else values[param]
                queryset = queryset.filter(**{lookup: value})
        if values.get('exclude_action'):
            queryset = queryset.exclude(action=values['exclude_action'])
        log_id = values.get('log_id', '').strip()
        if log_id:
            if not log_id.isascii() or not log_id.isdecimal() or len(log_id) > 19 or not 0 < int(log_id) <= 9223372036854775807:
                return queryset.none()
            queryset = queryset.filter(pk=int(log_id))
        return filter_dates(queryset, values)


def filter_context(request):
    values = {key: request.GET.get(key, '') for key in PARAMETERS}
    if not values['date_range'] and (values['start_date'] or values['end_date']):
        values['date_range'] = 'custom'
    entries = LogEntry.objects.all()
    names = {user.email.casefold(): user.get_full_name() for user in get_user_model().objects.filter(is_staff=True)}
    people = [(email, f'{names[email.casefold()]} ({email})' if email.casefold() in names else email)
              for email in entries.order_by('user_email').values_list('user_email', flat=True).distinct()]
    actions = [(action, ACTIONS.get(action, action.replace('_', ' ').capitalize()))
               for action in entries.order_by('action').values_list('action', flat=True).distinct()]
    types = [(kind, CATEGORIES.get(kind, 'Other records')) for kind in
             entries.order_by('changes__object_type').values_list('changes__object_type', flat=True).distinct() if kind]
    teams = list(entries.exclude(team_name__isnull=True).order_by('team_name').values_list('team_name', flat=True).distinct())
    chips = []
    def chip(label, keys):
        query = request.GET.copy()
        for key in [*keys, 'p', 'export']:
            query.pop(key, None)
        chips.append({'label': label, 'url': '?' + query.urlencode()})
    if values['staff_email']:
        chip('Person: ' + dict(people).get(values['staff_email'], values['staff_email']), ['staff_email'])
    if values['action']:
        chip('Action: ' + ACTIONS.get(values['action'], values['action']), ['action'])
    if values['exclude_action']:
        chip('Exclude action: ' + dict(actions).get(values['exclude_action'], values['exclude_action']), ['exclude_action'])
    if values['date_range'] or values['created_at__gte'] or values['created_at__lt']:
        label = dict(DATE_CHOICES).get(values['date_range'], 'Custom range')
        if label == 'Custom range':
            label = f"{values['start_date'] or 'Beginning'} – {values['end_date'] or 'Now'}"
        chip('Date: ' + label, ['date_range', 'start_date', 'end_date', 'created_at__gte', 'created_at__lt'])
    for key, label in [('team_name', 'Team'), ('object_type', 'Record category'), ('log_id', 'Log ID')]:
        if values[key]:
            chip(label + ': ' + (CATEGORIES.get(values[key], 'Other records') if key == 'object_type' else values[key]), [key])
    reset = request.GET.copy()
    for key in [*PARAMETERS, 'p', '_facets', 'export']:
        reset.pop(key, None)
    return {'activity_values': values, 'activity_people': people, 'activity_actions': actions,
            'activity_types': types, 'activity_teams': teams,
            'activity_dates': DATE_CHOICES, 'activity_chips': chips, 'activity_reset': '?' + reset.urlencode(),
            'activity_advanced': any(values[key] for key in ('team_name', 'object_type', 'log_id'))}
