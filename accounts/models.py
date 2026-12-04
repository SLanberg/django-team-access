from django.contrib.auth import get_backends, load_backend
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        return super().normalize_email(email).strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email.strip())

    async def aget_by_natural_key(self, email):
        return await self.aget(email__iexact=email.strip())

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('An email address is required.')
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if not extra_fields['is_staff'] or not extra_fields['is_superuser']:
            raise ValueError('A superuser must have is_staff=True and is_superuser=True.')
        return self.create_user(email, password, **extra_fields)

    def with_perm(self, perm, is_active=True, include_superusers=True, backend=None, obj=None):
        if backend is None:
            backends = get_backends()
            if len(backends) != 1:
                raise ValueError('Specify a backend when multiple backends are configured.')
            backend = backends[0]
        elif isinstance(backend, str):
            backend = load_backend(backend)
        else:
            raise TypeError('Backend must be a dotted import path.')
        if hasattr(backend, 'with_perm'):
            return backend.with_perm(perm, is_active=is_active,
                                     include_superusers=include_superusers, obj=obj)
        return self.none()


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=200)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_blocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    team = models.ForeignKey(
        'teams.Team', null=True, blank=True, on_delete=models.PROTECT,
        related_name='members',
    )
    is_team_lead = models.BooleanField(default=False)

    objects = UserManager()
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['name']

    class Meta:
        ordering = ['email']
        constraints = [
            models.UniqueConstraint(Lower('email'), name='user_email_case_insensitive'),
            models.CheckConstraint(
                condition=models.Q(team__isnull=True) | models.Q(is_staff=True),
                name='team_members_are_staff',
            ),
            models.CheckConstraint(
                condition=models.Q(is_team_lead=False)
                | (models.Q(is_staff=True) & models.Q(team__isnull=False)),
                name='team_leads_have_a_team',
            ),
            models.CheckConstraint(
                condition=models.Q(is_superuser=False) | models.Q(is_staff=True),
                name='superusers_are_staff',
            ),
            models.CheckConstraint(
                condition=models.Q(is_blocked=False) | models.Q(is_staff=False),
                name='blocked_accounts_are_customers',
            ),
        ]

    def clean(self):
        super().clean()
        self.email = type(self).objects.normalize_email(self.email)
        errors = {}
        if self.team_id and not self.is_staff:
            errors['team'] = 'Only staff users can belong to a team.'
        if self.is_team_lead and (not self.is_staff or not self.team_id):
            errors['is_team_lead'] = 'A team lead must be a staff member with a team.'
        if self.is_superuser and not self.is_staff:
            errors['is_staff'] = 'Superusers must be staff.'
        if self.is_blocked and self.is_staff:
            errors['is_blocked'] = 'Blocking applies to customers. Deactivate staff instead.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.email = type(self).objects.normalize_email(self.email)
        super().save(*args, **kwargs)

    def get_full_name(self):
        return self.name

    def get_short_name(self):
        return self.name

    def __str__(self):
        return self.email
