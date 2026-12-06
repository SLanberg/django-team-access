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

    def test_team_permissions_are_visible_disabled_and_personal_overlaps_removable(self):
        """Catches browser controls hiding team grants, allowing duplicates, or trapping overlaps."""
        from django.contrib.auth.models import Group, Permission
        from teams.models import Team
        from .testing import create_account

        admin = get_user_model().objects.create_superuser(
            'permissions-admin@example.com', PASSWORD, first_name='Admin', last_name='User',
        )
        team = Team.objects.create(name='Support')
        group = Group.objects.create(name='Support grants')
        inherited = Permission.objects.get(content_type__app_label='teams', codename='view_team')
        overlap = Permission.objects.get(content_type__app_label='teams', codename='change_team')
        extra = Permission.objects.get(content_type__app_label='teams', codename='add_team')
        group.permissions.add(inherited, overlap)
        team.groups.add(group)
        member = create_account('browser-member@example.com', is_staff=True, team=team)
        member.user_permissions.add(overlap)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(self.live_server_url + '/admin/login/')
                page.get_by_label('Email:', exact=True).fill(admin.email)
                page.get_by_label('Password:', exact=True).fill(PASSWORD)
                page.get_by_role('button', name='Log in', exact=True).click()
                page.goto(f'{self.live_server_url}/admin/accounts/user/{member.pk}/change/')
                available = page.locator('#id_user_permissions_from')
                chosen = page.locator('#id_user_permissions_to')
                inherited_option = chosen.locator(f'option[value="{inherited.pk}"]')
                expect(available).to_be_visible()
                expect(chosen).to_be_visible()
                expect(inherited_option).to_be_disabled()
                expect(inherited_option).to_contain_text('(added through teams)')
                # Filtering redraws the chosen list without making team grants removable.
                page.locator('#id_user_permissions_selected_input').fill('view team')
                page.locator('#id_user_permissions_selected_input').press('Backspace')
                expect(inherited_option).to_be_disabled()
                page.locator('#id_user_permissions_selected_input').fill('')
                page.locator('#id_user_permissions_selected_input').press('Backspace')
                page.locator('#id_user_permissions_remove_all').click()
                expect(inherited_option).to_have_count(1)
                expect(available.locator(f'option[value="{inherited.pk}"]')).to_have_count(0)
                available.select_option(str(overlap.pk))
                page.locator('#id_user_permissions_add').click()
                chosen.select_option(str(overlap.pk))
                page.locator('#id_user_permissions_remove').click()
                available.select_option(str(extra.pk))
                page.locator('#id_user_permissions_add').click()
                page.locator('input[name="_save"]').click()
                expect(page).to_have_url(self.live_server_url + '/admin/accounts/user/')
            finally:
                browser.close()
        self.assertSetEqual(set(member.user_permissions.values_list('pk', flat=True)), {extra.pk})
        self.assertTrue(member.has_perm('teams.change_team'))

    def test_staff_team_history_expands_inside_team_section(self):
        """Catches a hidden/unusable disclosure or history rendered outside the Team section."""
        from teams.models import Team
        from teams.services import set_membership
        from .testing import create_account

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
