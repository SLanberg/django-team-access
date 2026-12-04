from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright


class AdminBrowserTests(StaticLiveServerTestCase):
    def test_homepage_opens_admin_login(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(self.live_server_url)
                expect(page.get_by_label('Email:', exact=True)).to_be_visible()
                expect(page.get_by_label('Password:', exact=True)).to_be_visible()
                expect(page.get_by_role('button', name='Log in')).to_be_visible()
            finally:
                browser.close()
