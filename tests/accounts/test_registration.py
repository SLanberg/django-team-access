"""Account identity rules; provisional product decisions remain documented in README."""
from django.contrib.auth import get_user_model, authenticate
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from tests.helpers import PASSWORD, create_account


User = get_user_model()


class AccountIdentityTests(TestCase):
    def test_registration_normalizes_email_case(self):
        """Catches mixed-case email being persisted as a separate login identity."""
        user = create_account('Alex@Example.COM')

        user.refresh_from_db()

        self.assertEqual(user.email, 'alex@example.com')

    def test_registered_customer_can_login_with_different_email_case(self):
        """Catches case-sensitive lookup during authentication."""
        user = create_account('Alex@Example.COM')

        authenticated = authenticate(email='ALEX@EXAMPLE.COM', password=PASSWORD)

        self.assertEqual(authenticated, user)

    def test_registration_stores_a_hashed_password(self):
        """Catches plaintext storage or a hash that cannot verify the chosen password."""
        user = create_account()
        user.refresh_from_db()

        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))

    def test_wrong_password_cannot_authenticate_customer(self):
        """Catches accepting a recognized email without checking the password."""
        create_account()

        authenticated = authenticate(email='alex@example.com', password='wrong-password')

        self.assertIsNone(authenticated)

    def test_registration_creates_customer_without_staff_access_or_team(self):
        """Catches registration silently granting staff access or team membership."""
        user = create_account()
        user.refresh_from_db()

        self.assertFalse(user.is_staff)
        self.assertIsNone(user.team)

    def test_registration_records_creation_time(self):
        """Catches new accounts being saved without a creation timestamp."""
        user = create_account()
        user.refresh_from_db()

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

    def test_customers_cannot_join_teams_and_leads_require_teams(self):
        """Catches invalid role combinations becoming persisted accounts."""
        from teams.models import Team
        team = Team.objects.create(name='Identity checks')
        for fields in ({'team': team}, {'is_team_lead': True},
                       {'is_staff': True, 'is_team_lead': True}):
            with self.subTest(fields=fields):
                with self.assertRaises(ValidationError):
                    create_account('invalid-role@example.com', **fields)
                self.assertFalse(User.objects.filter(email='invalid-role@example.com').exists())
