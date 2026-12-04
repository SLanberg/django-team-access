"""Provisional account scenarios; the README contracts still need user confirmation."""
from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from .testing import PASSWORD, create_account

User = get_user_model()


class AccountIdentityTests(TestCase):
    def test_registered_customer_can_authenticate_with_different_email_case(self):
        """Catches case-sensitive login, plaintext storage, and accepting a wrong password."""
        user = create_account('Alex@Example.COM')
        user.refresh_from_db()
        self.assertEqual(user.email, 'alex@example.com')
        self.assertNotEqual(user.password, PASSWORD)
        self.assertEqual(authenticate(email='ALEX@EXAMPLE.COM', password=PASSWORD), user)
        self.assertIsNone(authenticate(email='alex@example.com', password='wrong-password'))
        self.assertFalse(user.is_staff)
        self.assertIsNone(user.team)
        self.assertIsNotNone(user.created_at)

    def test_registration_rejects_missing_or_blank_names_without_creating_an_account(self):
        """Catches accepting either absent name or whitespace as a person's name."""
        for field in ('first_name', 'last_name'):
            for value in (None, '', '   '):
                with self.subTest(field=field, value=value):
                    names = {'first_name': 'Alex', 'last_name': 'Rivera'}
                    if value is None:
                        names.pop(field)
                    else:
                        names[field] = value
                    with self.assertRaises(ValidationError):
                        User.objects.create_user('invalid@example.com', PASSWORD, **names)
                    self.assertFalse(User.objects.filter(email='invalid@example.com').exists())

    def test_name_accessors_return_full_name_and_given_name(self):
        """Catches losing the surname or showing the whole name as the short name."""
        user = User.objects.create_user('name@example.com', first_name='Alex', last_name='Rivera Chen')
        user.refresh_from_db()
        self.assertEqual(user.get_full_name(), 'Alex Rivera Chen')
        self.assertEqual(user.get_short_name(), 'Alex')

    def test_duplicate_email_is_rejected_regardless_of_case(self):
        """Catches two identities sharing a case-insensitive login address."""
        original = create_account()
        with self.assertRaises(ValidationError):
            create_account('ALEX@EXAMPLE.COM')
        self.assertEqual(list(User.objects.filter(email__iexact='alex@example.com')), [original])

    def test_bulk_writes_cannot_bypass_required_names_or_unique_email(self):
        """Catches imports bypassing identity constraints enforced during registration."""
        create_account()
        for email, first, last in (
            ('ALEX@example.com', 'Other', 'Person'),
            ('empty-first@example.com', '', 'Rivera'),
            ('empty-last@example.com', 'Alex', ''),
        ):
            with self.subTest(email=email):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    User.objects.bulk_create([User(email=email, first_name=first, last_name=last)])
                self.assertFalse(User.objects.filter(email=email).exists())

    def test_customers_cannot_join_teams_and_staff_cannot_be_blocked(self):
        """Catches invalid role combinations becoming persisted accounts."""
        from teams.models import Team
        team = Team.objects.create(name='Identity checks')
        for fields in ({'team': team}, {'is_team_lead': True},
                       {'is_staff': True, 'is_team_lead': True},
                       {'is_staff': True, 'is_blocked': True}):
            with self.subTest(fields=fields):
                with self.assertRaises(ValidationError):
                    create_account('invalid-role@example.com', **fields)
                self.assertFalse(User.objects.filter(email='invalid-role@example.com').exists())


class AccountAccessTests(TestCase):
    def test_blocking_or_deactivating_a_customer_revokes_login_and_existing_session(self):
        """Catches denying new logins while leaving an existing session usable."""
        for flag in ('is_blocked', 'is_active'):
            with self.subTest(flag=flag):
                user = create_account(f'{flag}@example.com')
                self.assertTrue(self.client.login(email=user.email, password=PASSWORD))
                User.objects.filter(pk=user.pk).update(**{flag: flag == 'is_blocked'})
                self.assertIsNone(authenticate(email=user.email, password=PASSWORD))
                response = self.client.get(reverse('admin:login'))
                self.assertFalse(response.wsgi_request.user.is_authenticated)
                self.client.logout()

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
