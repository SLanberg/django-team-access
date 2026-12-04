"""Visible login journey, including form submission, rather than markup alone."""
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from playwright.sync_api import expect, sync_playwright

from .testing import PASSWORD


class AdminBrowserTests(StaticLiveServerTestCase):
    def test_visitor_can_recover_from_wrong_password_and_login_with_email(self):
        """Catches broken redirects, unusable form controls, and a login that never authenticates."""
        get_user_model().objects.create_superuser(
            'browser-admin@example.com', PASSWORD, first_name='Browser', last_name='Administrator',
        )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(self.live_server_url)
                expect(page).to_have_url(self.live_server_url + '/admin/login/?next=/admin/')
                page.get_by_label('Email:', exact=True).fill('BROWSER-ADMIN@example.com')
                page.get_by_label('Password:', exact=True).fill('wrong-password')
                page.get_by_role('button', name='Log in', exact=True).click()
                expect(page.get_by_label('Password:', exact=True)).to_be_visible()
                expect(page.get_by_text('Site administration', exact=True)).not_to_be_visible()
                page.get_by_label('Password:', exact=True).fill(PASSWORD)
                page.get_by_role('button', name='Log in', exact=True).click()
                expect(page).to_have_url(self.live_server_url + '/admin/')
                expect(page.get_by_role('heading', name='Site administration', exact=True)).to_be_visible()
            finally:
                browser.close()
