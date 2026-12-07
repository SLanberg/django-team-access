"""Superusers can create accounts and manage credentials."""
from django.contrib.auth import get_user_model, authenticate
from django.test import TestCase
from django.urls import reverse
from tests.helpers import PASSWORD, create_account


User = get_user_model()


class SuperuserAdministrationTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'administrator@example.com', PASSWORD, first_name='Sam', last_name='Lee',
        )
        self.assertTrue(self.client.login(email='ADMINISTRATOR@example.com', password=PASSWORD))

    def test_superuser_can_create_a_customer_who_can_then_login(self):
        """Catches a successful-looking admin save that loses names or the password."""
        response = self.client.post(reverse('admin:accounts_user_add'), {
            'email': 'new@example.com', 'first_name': 'Jamie', 'last_name': 'Morgan',
            'password1': PASSWORD, 'password2': PASSWORD, 'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email='new@example.com')
        self.assertEqual(user.get_full_name(), 'Jamie Morgan')
        self.assertFalse(user.is_staff)
        self.assertEqual(authenticate(email='new@example.com', password=PASSWORD), user)

    def test_admin_rejects_each_missing_name_without_saving(self):
        """Catches an admin form silently creating incomplete identities."""
        for missing in ('first_name', 'last_name'):
            with self.subTest(missing=missing):
                data = {'email': 'incomplete@example.com', 'first_name': 'Jamie',
                        'last_name': 'Morgan', 'password1': PASSWORD, 'password2': PASSWORD,
                        'is_active': 'on', '_save': 'Save'}
                data.pop(missing)
                response = self.client.post(reverse('admin:accounts_user_add'), data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(missing, response.context['adminform'].form.errors)
                self.assertFalse(User.objects.filter(email='incomplete@example.com').exists())

    def test_superuser_can_reset_another_accounts_password(self):
        """Catches a password reset that leaves the old credential usable."""
        user = create_account()
        replacement = 'Replacement-password-810!'
        response = self.client.post(reverse('admin:auth_user_password_change', args=[user.pk]), {
            'password1': replacement, 'password2': replacement,
        })
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(authenticate(email=user.email, password=PASSWORD))
        self.assertEqual(authenticate(email=user.email, password=replacement), user)
