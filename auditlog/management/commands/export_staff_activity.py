from auditlog.management.export_base import ExportCommand


class Command(ExportCommand):
    help = 'Export activity by historical acting staff email.'
    mode = 'staff'
