"""Public CLI and admin export contracts."""
import csv
import io
import json
from unittest.mock import patch
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase
from django.urls import reverse

from auditlog.models import LogEntry


class ExportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser(
            'export-admin@example.com', 'test-password', first_name='Export', last_name='Admin')
        cls.staff = get_user_model().objects.create_user(
            'export-staff@example.com', 'test-password', first_name='Export', last_name='Staff', is_staff=True)
        for email, kind, day, hour in [('old@example.com', 'teams.team', 1, 0),
                                        ('old@example.com', 'teams.team', 2, 23),
                                        ('other@example.com', 'accounts.user', 2, 12),
                                        ('old@example.com', 'teams.team', 3, 0)]:
            LogEntry.objects.create(user_email=email, team_name='Archived team', action='UPDATE',
                object_id='42', object_repr='Historical, café', changes={'object_type': kind, 'name': ['old', 'new']},
                created_at=datetime(2026, 1, day, hour, 59, 59, tzinfo=timezone.utc))

    def command_rows(self, command, *args):
        output = io.StringIO()
        call_command(command, *args, stdout=output)
        return json.loads(output.getvalue())

    def test_staff_export_matches_historical_email_and_includes_deleted_identity(self):
        """Catches exporting all actors or resolving snapshots through current users."""
        rows = self.command_rows('export_staff_activity', '--email', 'OLD@example.com')
        self.assertEqual(len(rows), 3)
        self.assertEqual({row['user_email'] for row in rows}, {'old@example.com'})
        self.assertEqual(rows[0]['object_repr'], 'Historical, café')
        self.assertEqual(rows[0]['changes']['name'], ['old', 'new'])
        self.assertEqual(rows[0]['team_name'], 'Archived team')

    def test_object_export_separates_same_id_in_different_models(self):
        """Catches selecting solely by object ID."""
        rows = self.command_rows('export_object_history', '--object-type', 'accounts.user', '--object-id', '42')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['user_email'], 'other@example.com')

    def test_period_includes_end_of_day_and_excludes_neighboring_dates(self):
        """Catches midnight-only end bounds and ignored date restrictions."""
        rows = self.command_rows('export_history_by_period', '--start', '2026-01-02', '--end', '2026-01-02')
        self.assertEqual(len(rows), 2)
        self.assertEqual({row['created_at'] for row in rows}, {'2026-01-02T23:59:59Z', '2026-01-02T12:59:59Z'})

    def test_csv_file_preserves_nested_changes_and_quoted_unicode_text(self):
        """Catches malformed CSV, discarded changes, and broken Unicode output."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'history.csv'
            call_command('export_object_history', '--object-type', 'accounts.user', '--object-id', '42',
                         '--format', 'csv', '--output', str(path))
            with path.open(newline='', encoding='utf-8') as output:
                rows = list(csv.DictReader(output))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['object_repr'], 'Historical, café')
        self.assertEqual(json.loads(rows[0]['changes'])['name'], ['old', 'new'])

    def test_invalid_period_fails_before_creating_output(self):
        """Catches invalid dates silently exporting an unrestricted dataset."""
        for start, end in [('bad', '2026-01-02'), ('2026-01-03', '2026-01-02')]:
            with self.subTest(start=start), TemporaryDirectory() as directory:
                path = Path(directory) / 'invalid.json'
                with self.assertRaises(CommandError):
                    call_command('export_history_by_period', '--start', start, '--end', end, '--output', str(path))
                self.assertFalse(path.exists())

    def test_admin_exports_filtered_results_and_logs_each_download(self):
        """Catches ignored search/filter combinations and exporting only the visible page."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        filters = {'staff_email': 'old@example.com', 'object_type': 'teams.team',
                   'start_date': '2026-01-02', 'end_date': '2026-01-02', 'q': 'café', 'action': 'UPDATE'}
        response = self.client.get(url, filters)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'JSON — for integrations')
        self.assertContains(response, 'CSV — for spreadsheets')
        self.assertEqual(response.context['cl'].result_count, 1)
        for format in ('json', 'csv'):
            response = self.client.get(url, {**filters, 'export': format})
            self.assertEqual(response.status_code, 200)
            self.assertIn(f'audit-history.{format}', response['Content-Disposition'])
            rows = json.loads(response.content) if format == 'json' else list(csv.DictReader(io.StringIO(response.content.decode())))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['user_email'], 'old@example.com')
            entry = LogEntry.objects.filter(action='EXPORT').latest('pk')
            self.assertEqual(entry.actor_id, self.admin.pk)
            self.assertEqual(entry.user_email, self.admin.email)
            self.assertEqual(entry.team_name, self.admin.team.name if self.admin.team_id else None)
            self.assertEqual(entry.object_type, 'auditlog.logentry')
            self.assertEqual(entry.object_repr, 'Audit history')
            self.assertIsNone(entry.object_id)
            self.assertEqual(entry.changes['format'], format)
            self.assertEqual(entry.changes['row_count'], 1)
            self.assertEqual(entry.changes['filters'], {key: [value] for key, value in filters.items()})
        self.assertEqual(LogEntry.objects.filter(action='EXPORT').count(), 2)
        self.assertEqual(LogEntry.objects.count(), 6)

    def test_exports_include_stable_actor_id_in_json_and_csv(self):
        """Catches exports omitting the ID or substituting the target's ID."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        self.assertEqual(self.client.get(url, {'export': 'json'}).status_code, 200)
        for format in ('json', 'csv'):
            response = self.client.get(url, {'action': 'EXPORT', 'export': format})
            self.assertEqual(response.status_code, 200)
            rows = (json.loads(response.content) if format == 'json' else
                    list(csv.DictReader(io.StringIO(response.content.decode()))))
            self.assertTrue(rows)
            self.assertEqual({str(row['actor_id']) for row in rows}, {str(self.admin.pk)})

    def test_admin_export_rejects_staff_anonymous_and_invalid_parameters(self):
        """Catches direct download URLs bypassing superuser access or date validation."""
        url = reverse('admin:auditlog_logentry_changelist')
        self.assertEqual(self.client.get(url, {'export': 'json'}).status_code, 302)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url, {'export': 'csv'}).status_code, 403)
        self.client.force_login(self.admin)
        for params in ({'export': 'xml'}, {'export': 'json', 'start_date': 'bad'}):
            self.assertEqual(self.client.get(url, params).status_code, 400)

        self.assertFalse(LogEntry.objects.filter(action='EXPORT').exists())

    def test_admin_export_records_empty_download_without_exporting_its_own_entry(self):
        """Catches skipped empty downloads and audit entries leaking into their own file."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        response = self.client.get(url, {'export': 'json'})
        self.assertEqual(len(json.loads(response.content)), 4)
        self.assertEqual(LogEntry.objects.get(action='EXPORT').changes['row_count'], 4)
        response = self.client.get(url, {'staff_email': 'missing@example.com', 'export': 'json'})
        self.assertEqual(json.loads(response.content), [])
        self.assertEqual(LogEntry.objects.filter(action='EXPORT').latest('pk').changes['row_count'], 0)

    def test_admin_export_failure_does_not_record_success(self):
        """Catches logging an export before file generation succeeds."""
        self.client.force_login(self.admin)
        with patch('auditlog.admin.write_export', side_effect=OSError('Export failed')):
            with self.assertRaises(OSError):
                self.client.get(reverse('admin:auditlog_logentry_changelist'), {'export': 'json'})
        self.assertFalse(LogEntry.objects.filter(action='EXPORT').exists())

    def test_empty_exports_are_valid_and_csv_formula_text_is_inert(self):
        """Catches invalid empty JSON and spreadsheet formula execution."""
        self.assertEqual(self.command_rows('export_staff_activity', '--email', 'missing@example.com'), [])
        LogEntry.objects.create(user_email='formula@example.com', action='VIEW', object_repr='=1+1', changes={})
        output = io.StringIO()
        call_command('export_staff_activity', '--email', 'formula@example.com', '--format', 'csv', stdout=output)
        self.assertEqual(list(csv.DictReader(io.StringIO(output.getvalue())))[0]['object_repr'], "'=1+1")

    def test_admin_export_includes_matches_beyond_current_page(self):
        """Catches downloads built from the paginated result list."""
        from auditlog.admin import ActionHistoryAdmin
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        with patch.object(ActionHistoryAdmin, 'list_per_page', 1):
            page = self.client.get(url, {'staff_email': 'old@example.com'})
            self.assertEqual(len(page.context['cl'].result_list), 1)
            response = self.client.get(url, {'staff_email': 'old@example.com', 'export': 'json'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 3)

    def test_date_presets_use_inclusive_utc_days_and_exports_match_results(self):
        """Catches preset dates being ignored or downloads using different date bounds."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        with patch('auditlog.filters.timezone.now', return_value=datetime(2026, 1, 2, 12, tzinfo=timezone.utc)):
            for preset, count in [('today', 2), ('week', 3), ('month', 3)]:
                with self.subTest(preset=preset):
                    response = self.client.get(url, {'date_range': preset, 'export': 'json'})
                    self.assertEqual(len(json.loads(response.content)), count)

    def test_filters_show_friendly_choices_and_chips_can_remove_one_filter(self):
        """Catches technical labels, missing historical people, and chips clearing unrelated filters."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        response = self.client.get(url, {'staff_email': 'old@example.com', 'action': 'UPDATE', 'object_type': 'teams.team'})
        self.assertContains(response, 'More filters')
        self.assertContains(response, '>Updated</option>')
        self.assertContains(response, '>Teams</option>')
        self.assertContains(response, '<option value="old@example.com">old@example.com</option>', html=True)
        self.assertNotContains(response, 'Show counts')
        self.assertNotContains(response, 'Object type (app.model)')
        chips = response.context['activity_chips']
        person_chip = next(chip for chip in chips if chip['label'].startswith('Person:'))
        unfiltered_person = self.client.get(url + person_chip['url'])
        self.assertEqual(unfiltered_person.status_code, 200)
        self.assertEqual(unfiltered_person.context['activity_values']['staff_email'], '')
        self.assertEqual(unfiltered_person.context['activity_values']['action'], 'UPDATE')
        self.assertEqual(unfiltered_person.context['activity_values']['object_type'], 'teams.team')

    def test_log_id_is_visible_in_list_and_details_and_finds_only_that_entry(self):
        """Catches confusing target IDs with log IDs or matching partial log numbers."""
        self.client.force_login(self.admin)
        entry = LogEntry.objects.filter(user_email='other@example.com').get()
        url = reverse('admin:auditlog_logentry_changelist')
        response = self.client.get(url, {'log_id': str(entry.pk)})
        self.assertEqual(list(response.context['cl'].queryset), [entry])
        self.assertContains(response, 'Log ID')
        self.assertContains(response, f'>{entry.pk}</a>', html=False)
        self.assertNotContains(response, 'Find a record by name')
        self.assertNotContains(response, 'Record number (optional)')
        self.assertContains(response, f'Log ID: {entry.pk}')
        search = self.client.get(url, {'q': str(entry.pk)})
        self.assertIn(entry, list(search.context['cl'].queryset))
        exported = self.client.get(url, {'log_id': str(entry.pk), 'export': 'json'})
        self.assertEqual([row['id'] for row in json.loads(exported.content)], [entry.pk])
        details = self.client.get(reverse('admin:auditlog_logentry_change', args=[entry.pk]))
        self.assertContains(details, 'Log ID:')
        self.assertContains(details, f'<div class="readonly">{entry.pk}</div>', html=True)

    def test_invalid_or_missing_log_ids_never_export_all_entries(self):
        """Catches invalid ID input turning into an unrestricted export or server error."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        for value in ('not-a-number', '-1', '0', '999999999999999999999999', '999999'):
            with self.subTest(value=value):
                response = self.client.get(url, {'log_id': value, 'export': 'json'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(json.loads(response.content), [])

    def test_excluded_action_is_hidden_from_list_and_both_export_formats(self):
        """Catches ignored exclusions or exports dropping the person filter."""
        self.client.force_login(self.admin)
        LogEntry.objects.create(user_email='old@example.com', action='LIST_VIEW', changes={})
        expected_ids = set(LogEntry.objects.filter(user_email='old@example.com', action='UPDATE').values_list('pk', flat=True))
        url = reverse('admin:auditlog_logentry_changelist')
        filters = {'staff_email': 'old@example.com', 'exclude_action': 'LIST_VIEW'}
        page = self.client.get(url, filters)
        self.assertEqual(page.status_code, 200)
        self.assertEqual({entry.pk for entry in page.context['cl'].queryset}, expected_ids)
        self.assertContains(page, '<option value="LIST_VIEW" selected>List view</option>', html=True)
        self.assertContains(page, 'exclude_action=LIST_VIEW&amp;export=csv')
        for format in ('json', 'csv'):
            with self.subTest(format=format):
                response = self.client.get(url, {**filters, 'export': format})
                self.assertEqual(response.status_code, 200)
                rows = (json.loads(response.content) if format == 'json' else
                        list(csv.DictReader(io.StringIO(response.content.decode()))))
                self.assertEqual({int(row['id']) for row in rows}, expected_ids)

    def test_exclusion_chip_removes_only_exclusion_and_reset_clears_it(self):
        """Catches sticky exclusions and chip links clearing unrelated filters."""
        self.client.force_login(self.admin)
        url = reverse('admin:auditlog_logentry_changelist')
        filters = {'action': 'UPDATE', 'exclude_action': 'UPDATE', 'staff_email': 'old@example.com'}
        page = self.client.get(url, filters)
        self.assertEqual(page.context['cl'].result_count, 0)
        chip = next(chip for chip in page.context['activity_chips'] if chip['label'] == 'Exclude action: Updated')
        cleared = self.client.get(url + chip['url'])
        self.assertEqual(cleared.context['cl'].result_count, 3)
        self.assertEqual(cleared.context['activity_values']['action'], 'UPDATE')
        self.assertEqual(cleared.context['activity_values']['staff_email'], 'old@example.com')
        reset = self.client.get(url + page.context['activity_reset'])
        self.assertEqual(reset.context['activity_values']['exclude_action'], '')
