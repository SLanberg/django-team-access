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
    first_name = models.CharField(max_length=200)
    last_name = models.CharField(max_length=200)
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
    REQUIRED_FIELDS = ['first_name', 'last_name']

    class Meta:
        ordering = ['email']
        indexes = [models.Index(
            fields=['email'], name='customer_email_idx',
            condition=models.Q(is_staff=False, is_superuser=False),
        )]
        constraints = [
            models.CheckConstraint(condition=~models.Q(first_name=''), name='user_first_name_required'),
            models.CheckConstraint(condition=~models.Q(last_name=''), name='user_last_name_required'),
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
        ]

    def clean(self):
        super().clean()
        self.first_name = self.first_name.strip()
        self.last_name = self.last_name.strip()
        self.email = type(self).objects.normalize_email(self.email)
        errors = {}
        if not self.first_name:
            errors['first_name'] = 'First name is required.'
        if not self.last_name:
            errors['last_name'] = 'Last name is required.'
        if self.team_id and not self.is_staff:
            errors['team'] = 'Only staff users can belong to a team.'
        if self.is_team_lead and (not self.is_staff or not self.team_id):
            errors['is_team_lead'] = 'A team lead must be a staff member with a team.'
        if self.is_superuser and not self.is_staff:
            errors['is_staff'] = 'Superusers must be staff.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.email = type(self).objects.normalize_email(self.email)
        super().save(*args, **kwargs)

    def get_full_name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    @property
    def is_authorized_superuser(self):
        """Use for access decisions; is_superuser alone only describes a role."""
        return self.is_active and not self.is_blocked and self.is_superuser

    # Blocking must take precedence over PermissionsMixin's superuser shortcuts.
    def has_perm(self, perm, obj=None):
        return not self.is_blocked and super().has_perm(perm, obj)

    async def ahas_perm(self, perm, obj=None):
        return not self.is_blocked and await super().ahas_perm(perm, obj)

    def has_module_perms(self, app_label):
        return not self.is_blocked and super().has_module_perms(app_label)

    async def ahas_module_perms(self, app_label):
        return not self.is_blocked and await super().ahas_module_perms(app_label)

    def get_short_name(self):
        return self.first_name

    def __str__(self):
        return self.email


class TeamMembershipHistory(models.Model):
    """Values at the time of a movement; team IDs deliberately have no foreign key."""
    user_id = models.PositiveBigIntegerField(db_index=True)
    user_label = models.CharField(max_length=254)
    team_id = models.PositiveBigIntegerField(null=True, blank=True)
    team_name = models.CharField(max_length=200, null=True, blank=True)
    is_lead = models.BooleanField(null=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    kind = models.CharField(max_length=16, default='change', choices=[
        ('change', 'Change'), ('baseline', 'Baseline'), ('legacy', 'Legacy event'),
    ])

    class Meta:
        ordering = ('-created_at', '-pk')


class LegacyAccessSnapshot(models.Model):
    """Restricted cutover evidence; never consulted by authorization or registered in admin."""
    user_id = models.PositiveBigIntegerField(unique=True)
    grants = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)


class Customer(User):
    class Meta:
        proxy = True
        verbose_name = 'customer'
        verbose_name_plural = 'customers'
        permissions = [
            ('block_customer', 'Can block customer'),
            ('unblock_customer', 'Can unblock customer'),
            ('export_customer', 'Can export customer data'),
        ]


class StaffMembership(User):
    class Meta:
        proxy = True
        verbose_name = 'staff membership'
        verbose_name_plural = 'staff memberships'
        default_permissions = ()
        permissions = [
            ('block_staffmembership', 'Can block staff account'),
            ('unblock_staffmembership', 'Can unblock staff account'),
        ]


class StagingDemoSetup(models.Model):
    """Receipt for one-time demo initialization; reruns must preserve later edits."""
    key = models.CharField(max_length=32, primary_key=True)
    completed_at = models.DateTimeField(default=timezone.now, editable=False)
