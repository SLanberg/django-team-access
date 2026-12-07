"""Exercise the filter panel and export menu as a person would use them."""
import json
from pathlib import Path
from datetime import datetime, timezone

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from auditlog.models import LogEntry


class ActivityFilterBrowserTests(StaticLiveServerTestCase):
    def test_filter_review_export_and_reset_work_on_desktop_and_mobile(self):
        """Catches unusable controls, incorrect disclosures, broken exports, and overflow."""
        user = get_user_model().objects.create_superuser(
            'filter-admin@example.com', 'test-password', first_name='Filter', last_name='Admin')
        for email, day in [('archived@example.com', 2), ('other@example.com', 3)]:
            LogEntry.objects.create(user_email=email, action='UPDATE', object_id='42',
                object_repr='Archived team', changes={'object_type': 'teams.team'},
                created_at=datetime(2026, 1, day, 12, tzinfo=timezone.utc))
        entry_id = LogEntry.objects.get(user_email='archived@example.com').pk
        self.client.force_login(user)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(viewport={'width': 1440, 'height': 1100})
                context.add_cookies([{'name': 'sessionid', 'value': self.client.cookies['sessionid'].value,
                                     'url': self.live_server_url}])
                page = context.new_page()
                page.goto(self.live_server_url + '/admin/auditlog/logentry/')
                expect(page.get_by_label('From', exact=True)).not_to_be_visible()
                expect(page.get_by_label('Team', exact=True)).not_to_be_visible()
                page.get_by_label('Person', exact=True).fill('archived@example.com')
                page.get_by_label('Action', exact=True).select_option(label='Updated')
                page.get_by_label('Date', exact=True).select_option(label='Custom range')
                page.get_by_label('From', exact=True).fill('2026-01-02')
                page.get_by_label('Through', exact=True).fill('2026-01-02')
                page.get_by_role('button', name='Apply filters', exact=True).click()
                expect(page.locator('#result_list tbody tr')).to_have_count(1)
                expect(page.get_by_label('Current results')).to_contain_text('1 activity found')
                page.screenshot(path='/tmp/audit-filters-desktop.png', full_page=True)
                page.get_by_text('Export', exact=True).click()
                with page.expect_download() as downloaded:
                    page.get_by_role('link', name='JSON — for integrations').click()
                download = downloaded.value
                self.assertEqual(download.suggested_filename, 'audit-history.json')
                rows = json.loads(Path(download.path()).read_text(encoding='utf-8'))
                self.assertEqual([row['user_email'] for row in rows], ['archived@example.com'])
                page.get_by_text('More filters', exact=True).click()
                expect(page.get_by_label('Team', exact=True)).to_be_visible()
                page.get_by_label('Log ID', exact=True).fill(str(entry_id))
                page.get_by_role('button', name='Apply filters', exact=True).click()
                expect(page.locator('#result_list tbody tr')).to_have_count(1)
                expect(page.get_by_role('columnheader', name='Log ID', exact=True)).to_be_visible()
                page.get_by_role('link', name=str(entry_id), exact=True).click()
                expect(page.locator('.field-log_id .readonly')).to_have_text(str(entry_id))
                page.go_back()
                page.get_by_role('link', name='Remove Person: archived@example.com', exact=True).click()
                expect(page.get_by_label('Person', exact=True)).to_have_value('')
                expect(page.get_by_label('Action', exact=True)).to_have_value('UPDATE')
                page.get_by_role('link', name='Reset', exact=True).click()
                expect(page.locator('#result_list tbody tr')).to_have_count(3)
                page.set_viewport_size({'width': 390, 'height': 844})
                page.get_by_text('Export', exact=True).click()
                menu = page.locator('.activity-export > div')
                expect(menu).to_be_visible()
                box = menu.bounding_box()
                self.assertGreaterEqual(box['x'], 0)
                self.assertLessEqual(box['x'] + box['width'], 390)
                page.get_by_text('Export', exact=True).click()
                page.screenshot(path='/tmp/audit-filters-mobile.png', full_page=True)
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
            finally:
                browser.close()
