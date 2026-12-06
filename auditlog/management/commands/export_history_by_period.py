from auditlog.management.export_base import ExportCommand


class Command(ExportCommand):
    help = 'Export history between inclusive UTC dates.'
    mode = 'period'
