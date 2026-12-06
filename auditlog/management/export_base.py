from django.core.management.base import BaseCommand, CommandError
from auditlog.exports import filter_period, write_export
from auditlog.models import LogEntry


class ExportCommand(BaseCommand):
    mode = None

    def add_arguments(self, parser):
        parser.add_argument('--format', choices=('json', 'csv'), default='json')
        parser.add_argument('--output', help='UTF-8 destination file; defaults to stdout.')
        parser.add_argument('--start', required=self.mode == 'period', help='First UTC date, YYYY-MM-DD (inclusive).')
        parser.add_argument('--end', required=self.mode == 'period', help='Last UTC date, YYYY-MM-DD (inclusive).')
        if self.mode == 'staff':
            parser.add_argument('--email', required=True, help='Historical acting staff email.')
        if self.mode == 'object':
            parser.add_argument('--object-type', required=True, help='Model label, e.g. accounts.user.')
            parser.add_argument('--object-id', required=True)

    def handle(self, *args, **options):
        queryset = LogEntry.objects.all()
        if self.mode == 'staff':
            queryset = queryset.filter(user_email__iexact=options['email'])
        if self.mode == 'object':
            queryset = queryset.filter(changes__object_type=options['object_type'], object_id=options['object_id'])
        try:
            queryset = filter_period(queryset, options['start'], options['end'])
            if options['output']:
                with open(options['output'], 'w', encoding='utf-8', newline='') as output:
                    write_export(queryset, output, options['format'])
            else:
                write_export(queryset, self.stdout, options['format'])
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
