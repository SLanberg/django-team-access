"""Login, account revocation, and access to the admin."""
from django.contrib.auth import get_user_model, authenticate
from django.test import TestCase
from django.urls import reverse
from tests.helpers import PASSWORD, create_account


User = get_user_model()


class AccountAccessTests(TestCase):
    def test_blocked_customer_loses_login_and_existing_session(self):
        """Catches blocked accounts retaining a login or an existing session."""
        user = create_account()
        self.assertTrue(self.client.login(email=user.email, password=PASSWORD))

        User.objects.filter(pk=user.pk).update(is_blocked=True)

        self.assertIsNone(authenticate(email=user.email, password=PASSWORD))
        response = self.client.get(reverse('admin:login'))
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_deactivated_customer_loses_login_and_existing_session(self):
        """Catches deactivated accounts retaining a login or an existing session."""
        user = create_account()
        self.assertTrue(self.client.login(email=user.email, password=PASSWORD))

        User.objects.filter(pk=user.pk).update(is_active=False)

        self.assertIsNone(authenticate(email=user.email, password=PASSWORD))
        response = self.client.get(reverse('admin:login'))
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_active_customer_can_login_but_cannot_enter_admin(self):
        """Catches treating successful authentication as permission to administer."""
        user = create_account()
        self.assertTrue(self.client.login(email=user.email, password=PASSWORD))
        self.assertRedirects(self.client.get('/admin/'), '/admin/login/?next=/admin/')

    def test_deactivated_staff_cannot_login_to_admin(self):
        """Catches applying account deactivation only to customers."""
        user = create_account(is_staff=True, is_active=False)
        response = self.client.post('/admin/login/', {'username': user.email, 'password': PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_homepage_takes_visitors_to_admin_login(self):
        """Catches broken landing redirects or a login page without usable fields."""
        response = self.client.get('/', follow=True)
        self.assertEqual(response.request['PATH_INFO'], '/admin/login/')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
