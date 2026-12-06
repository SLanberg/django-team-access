from auditlog.management.export_base import ExportCommand


class Command(ExportCommand):
    help = 'Export history for an object type and ID.'
    mode = 'object'
