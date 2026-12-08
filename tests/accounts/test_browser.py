"""Visible login journey, including form submission, rather than markup alone."""
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import tag
from playwright.sync_api import expect, sync_playwright

from tests.helpers import PASSWORD


@tag('browser')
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

    def test_account_editor_has_no_direct_permission_controls(self):
        """Catches stale browser widgets offering a second grant mechanism."""
        from tests.helpers import create_account

        admin = create_account('permissions-admin@example.com', is_staff=True, is_superuser=True)
        member = create_account('browser-member@example.com', is_staff=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(self.live_server_url + '/admin/login/')
                page.get_by_label('Email:', exact=True).fill(admin.email)
                page.get_by_label('Password:', exact=True).fill(PASSWORD)
                page.get_by_role('button', name='Log in', exact=True).click()
                page.goto(f'{self.live_server_url}/admin/accounts/user/{member.pk}/change/')
                expect(page.locator('[name="user_permissions"]')).to_have_count(0)
                expect(page.locator('[name="groups"]')).to_have_count(0)
                page.locator('input[name="_save"]').click()
                expect(page).to_have_url(self.live_server_url + '/admin/accounts/user/')
            finally:
                browser.close()

    def test_staff_team_history_expands_inside_team_section(self):
        """Catches a hidden/unusable disclosure or history rendered outside the Team section."""
        from teams.models import Team
        from teams.services import set_membership
        from tests.helpers import create_account

        admin = create_account('history-admin@example.com', is_staff=True, is_superuser=True)
        sales = Team.objects.create(name='History Sales')
        support = Team.objects.create(name='History Support')
        member = create_account('history-member@example.com', is_staff=True, team=sales)
        set_membership(actor=admin, user=member, team=support)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(self.live_server_url + '/admin/login/')
                page.get_by_label('Email:', exact=True).fill(admin.email)
                page.get_by_label('Password:', exact=True).fill(PASSWORD)
                page.get_by_role('button', name='Log in', exact=True).click()
                page.goto(f'{self.live_server_url}/admin/accounts/user/{member.pk}/change/')
                section = page.locator('fieldset').filter(
                    has=page.get_by_role('heading', name='Team', exact=True),
                )
                # Catches Django's empty readonly label leaving a visible colon.
                expect(section.locator('.field-team_history label')).not_to_be_visible()
                history = section.locator('details.team-history')
                expect(history.locator('table')).not_to_be_visible()
                history.locator('summary').click()
                expect(history.locator('table')).to_be_visible()
                rows = history.locator('tbody tr')
                expect(rows).to_have_count(2)
                expect(rows.nth(0)).to_contain_text('History Support')
                expect(rows.nth(1)).to_contain_text('History Sales')
                history.locator('summary').click()
                expect(history.locator('table')).not_to_be_visible()
            finally:
                browser.close()

    def test_account_block_checkboxes_save_for_staff_leads_and_superusers(self):
        """Catches checkbox changes that fail to persist through Save in the back office."""
        from django.contrib.auth.models import Group, Permission
        from teams.models import Team
        from tests.helpers import create_account

        team = Team.objects.create(name='Browser blockers')
        group = Group.objects.create(name='Browser blocking grants')
        team.groups.add(group)
        group.permissions.set(Permission.objects.filter(
            content_type__app_label='accounts',
            codename__in=['block_customer', 'unblock_customer',
                          'block_staffmembership', 'unblock_staffmembership'],
        ))
        operator = create_account('browser-operator@example.com', is_staff=True, team=team)
        lead = create_account('browser-lead@example.com', is_staff=True, is_team_lead=True, team=team)
        root = create_account('browser-root@example.com', is_staff=True, is_superuser=True)
        customer = create_account('browser-client@example.com')
        staff = create_account('browser-staff@example.com', is_staff=True, team=team)
        other_root = create_account('browser-other-root@example.com', is_staff=True, is_superuser=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                for actor, target, section in ((operator, customer, 'customer'),
                                               (lead, staff, 'staffmembership'),
                                               (root, other_root, 'user')):
                    context = browser.new_context()
                    page = context.new_page()
                    page.goto(self.live_server_url + '/admin/login/')
                    page.get_by_label('Email:', exact=True).fill(actor.email)
                    page.get_by_label('Password:', exact=True).fill(PASSWORD)
                    page.get_by_role('button', name='Log in', exact=True).click()
                    expect(page).to_have_url(self.live_server_url + '/admin/')
                    detail = f'{self.live_server_url}/admin/accounts/{section}/{target.pk}/change/'
                    page.goto(detail)
                    page.get_by_role('checkbox', name='Is blocked', exact=True).check()
                    page.locator('input[name="_save"]').click()
                    expect(page).to_have_url(f'{self.live_server_url}/admin/accounts/{section}/')
                    page.goto(detail)
                    expect(page.get_by_role('checkbox', name='Is blocked', exact=True)).to_be_checked()
                    page.get_by_role('checkbox', name='Is blocked', exact=True).uncheck()
                    page.locator('input[name="_save"]').click()
                    expect(page).to_have_url(f'{self.live_server_url}/admin/accounts/{section}/')
                    page.goto(detail)
                    expect(page.get_by_role('checkbox', name='Is blocked', exact=True)).not_to_be_checked()
                    context.close()
            finally:
                browser.close()
