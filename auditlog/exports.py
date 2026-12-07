"""Shared, snapshot-only audit exports."""
import csv
import json
from datetime import datetime, time, timedelta, timezone

from django.core.serializers.json import DjangoJSONEncoder

FIELDS = ('id', 'created_at', 'actor_id', 'user_email', 'team_name', 'action', 'object_type',
          'object_id', 'object_repr', 'changes')


def period_bounds(start, end):
    try:
        first = datetime.strptime(start, '%Y-%m-%d').date() if start else None
        last = datetime.strptime(end, '%Y-%m-%d').date() if end else None
        if first and last and first > last:
            raise ValueError('Start date must be on or before end date.')
        return (datetime.combine(first, time.min, timezone.utc) if first else None,
                datetime.combine(last + timedelta(days=1), time.min, timezone.utc) if last else None)
    except (ValueError, OverflowError) as exc:
        raise ValueError('Use valid YYYY-MM-DD dates with start on or before end.') from exc


def filter_period(queryset, start, end):
    first, after = period_bounds(start, end)
    if first:
        queryset = queryset.filter(created_at__gte=first)
    if after:
        queryset = queryset.filter(created_at__lt=after)
    return queryset


def write_export(queryset, output, format):
    if format not in ('json', 'csv'):
        raise ValueError('Format must be json or csv.')
    writer = csv.writer(output) if format == 'csv' else None
    if writer:
        writer.writerow(FIELDS)
    else:
        output.write('[')
    first = True
    count = 0
    for entry in queryset.iterator():
        row = {field: getattr(entry, field) for field in FIELDS}
        if writer:
            row['changes'] = json.dumps(row['changes'], ensure_ascii=False)
            row['created_at'] = row['created_at'].isoformat()
            # Keep spreadsheet applications from interpreting snapshot text as formulas.
            writer.writerow([("'" + value if isinstance(value, str) and value.startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else value)
                             for value in row.values()])
        else:
            output.write(('' if first else ',') + json.dumps(row, cls=DjangoJSONEncoder, ensure_ascii=False))
        first = False
        count += 1
    if not writer:
        output.write(']\n')
    return count
