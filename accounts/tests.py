from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AccountTests(TestCase):
    def test_email_login_is_case_insensitive_and_password_is_hashed(self):
        user = User.objects.create_user('Person@Example.COM', 'a-test-password', name='Person')
        self.assertEqual(user.email, 'person@example.com')
        self.assertNotEqual(user.password, 'a-test-password')
        self.assertTrue(user.check_password('a-test-password'))
        self.assertEqual(authenticate(email='PERSON@example.com', password='a-test-password'), user)
        self.assertIsNotNone(user.id)
        self.assertIsNotNone(user.created_at)

    def test_case_insensitive_email_uniqueness_is_enforced_by_database(self):
        User.objects.create_user('person@example.com', name='Person')
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.bulk_create([User(email='PERSON@example.com', name='Duplicate')])

    def test_blocked_and_inactive_accounts_cannot_authenticate(self):
        for flags in ({'is_blocked': True}, {'is_active': False}):
            with self.subTest(flags=flags):
                user = User.objects.create_user(f'user{len(flags)}{next(iter(flags))}@example.com',
                                                'test-password', name='Person', **flags)
                self.assertIsNone(authenticate(email=user.email, password='test-password'))

    def test_customer_cannot_access_admin(self):
        user = User.objects.create_user('customer@example.com', name='Customer')
        self.client.force_login(user)
        response = self.client.get(reverse('admin:index'))
        self.assertRedirects(response, '/admin/login/?next=/admin/')

    def test_blocking_customer_invalidates_existing_session(self):
        user = User.objects.create_user('customer@example.com', name='Customer')
        self.client.force_login(user)
        user.is_blocked = True
        user.save(update_fields=['is_blocked'])
        response = self.client.get(reverse('admin:login'))
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_home_redirects_to_working_admin_login(self):
        response = self.client.get('/', follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain[0], ('/admin/', 302))
        self.assertContains(response, 'Log in')

    def test_superuser_can_be_created_with_email_and_name(self):
        user = User.objects.create_superuser('admin@example.com', 'test-password', name='Admin')
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('admin:accounts_user_add')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:accounts_user_change', args=[user.pk])).status_code, 200)

    def test_superuser_can_create_user_in_admin(self):
        admin = User.objects.create_superuser('admin@example.com', 'test-password', name='Admin')
        self.client.force_login(admin)
        response = self.client.post(reverse('admin:accounts_user_add'), {
            'email': 'new@example.com', 'name': 'New Customer',
            'password1': 'Strong-test-password-719', 'password2': 'Strong-test-password-719',
            'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email='new@example.com')
        self.assertTrue(user.check_password('Strong-test-password-719'))
        self.assertFalse(user.is_staff)

    def test_invalid_lead_and_customer_team_assignments_are_rejected(self):
        from teams.models import Team
        team = Team.objects.create(name='Support')
        for values in ({'is_team_lead': True}, {'team': team}, {'is_staff': True, 'is_blocked': True}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                User.objects.create_user('invalid@example.com', name='Invalid', **values)
