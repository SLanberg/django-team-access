"""Visible activity filtering, downloads, record lookup, and mobile layout."""
import json
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import tag
from playwright.sync_api import expect

from auditlog.models import LogEntry
from tests.helpers import authenticated_browser_page, create_account


@tag('browser')
class ActivityFilterBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        admin = create_account('filter-admin@example.com', is_staff=True, is_superuser=True)
        self.client.force_login(admin)
        self.session_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        self.activity_url = self.live_server_url + '/admin/auditlog/logentry/'
        self.archived_entry = LogEntry.objects.create(
            user_email='archived@example.com', action='UPDATE', object_id='42',
            object_repr='Archived team', changes={'object_type': 'teams.team'},
            created_at=datetime(2026, 1, 2, 12, tzinfo=timezone.utc),
        )
        LogEntry.objects.create(
            user_email='other@example.com', action='UPDATE', object_id='42',
            object_repr='Other team', changes={'object_type': 'teams.team'},
            created_at=datetime(2026, 1, 3, 12, tzinfo=timezone.utc),
        )

    def test_filters_can_be_applied_removed_individually_and_reset(self):
        """Catches ignored filters, chips clearing unrelated filters, or a broken reset."""
        with authenticated_browser_page(self.live_server_url, self.session_cookie) as page:
            page.goto(self.activity_url)
            expect(page.get_by_label('From', exact=True)).not_to_be_visible()
            expect(page.get_by_label('Team', exact=True)).not_to_be_visible()

            page.get_by_label('Person', exact=True).fill('archived@example.com')
            page.get_by_label('Action', exact=True).select_option(label='Updated')
            page.get_by_label('Date', exact=True).select_option(label='Custom range')
            page.get_by_label('From', exact=True).fill('2026-01-02')
            page.get_by_label('Through', exact=True).fill('2026-01-02')
            page.get_by_role('button', name='Apply filters', exact=True).click()

            rows = page.locator('#result_list tbody tr')
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text('archived@example.com')

            page.get_by_role('link', name='Remove Person: archived@example.com', exact=True).click()

            expect(page.get_by_label('Person', exact=True)).to_have_value('')
            expect(page.get_by_label('Action', exact=True)).to_have_value('UPDATE')
            expect(page.get_by_label('From', exact=True)).to_have_value('2026-01-02')

            page.get_by_role('link', name='Reset', exact=True).click()

            expect(rows).to_have_count(2)
            expect(page.get_by_label('Action', exact=True)).to_have_value('')
            expect(page.get_by_label('Date', exact=True)).to_have_value('')

    def test_json_download_contains_only_filtered_activity(self):
        """Catches the visible export control downloading entries outside the selected filters."""
        with authenticated_browser_page(self.live_server_url, self.session_cookie) as page:
            page.goto(self.activity_url)
            page.get_by_label('Person', exact=True).fill('archived@example.com')
            page.get_by_label('Action', exact=True).select_option(label='Updated')
            page.get_by_label('Date', exact=True).select_option(label='Custom range')
            page.get_by_label('From', exact=True).fill('2026-01-02')
            page.get_by_label('Through', exact=True).fill('2026-01-02')
            page.get_by_role('button', name='Apply filters', exact=True).click()
            page.get_by_text('Export filtered entries', exact=True).click()

            with page.expect_download() as downloaded:
                page.get_by_role('link', name='JSON — for integrations').click()

            download = downloaded.value
            self.assertEqual(download.suggested_filename, 'audit-history.json')
            rows = json.loads(Path(download.path()).read_text(encoding='utf-8'))
            self.assertEqual([row['user_email'] for row in rows], ['archived@example.com'])

    def test_advanced_log_id_filter_opens_the_matching_record(self):
        """Catches hidden advanced controls or a log link opening a different record."""
        with authenticated_browser_page(self.live_server_url, self.session_cookie) as page:
            page.goto(self.activity_url)
            page.get_by_text('More filters', exact=True).click()
            expect(page.get_by_label('Team', exact=True)).to_be_visible()
            page.get_by_label('Log ID', exact=True).fill(str(self.archived_entry.pk))

            page.get_by_role('button', name='Apply filters', exact=True).click()

            expect(page.locator('#result_list tbody tr')).to_have_count(1)
            expect(page.get_by_role('columnheader', name='Log ID', exact=True)).to_be_visible()
            page.get_by_role('link', name=str(self.archived_entry.pk), exact=True).click()
            expect(page.locator('.field-log_id .readonly')).to_have_text(str(self.archived_entry.pk))

    def test_mobile_export_menu_stays_inside_the_viewport(self):
        """Catches an export menu or page layout that requires horizontal scrolling on a phone."""
        with authenticated_browser_page(
            self.live_server_url, self.session_cookie, viewport={'width': 390, 'height': 844},
        ) as page:
            page.goto(self.activity_url)

            page.get_by_text('Export filtered entries', exact=True).click()

            menu = page.locator('.activity-export > div')
            expect(menu).to_be_visible()
            box = menu.bounding_box()
            self.assertGreaterEqual(box['x'], 0)
            self.assertLessEqual(box['x'] + box['width'], 390)
            self.assertTrue(page.evaluate(
                'document.documentElement.scrollWidth <= window.innerWidth',
            ))
