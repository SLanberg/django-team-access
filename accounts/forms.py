from django.contrib.auth.forms import BaseUserCreationForm, UserChangeForm

from .models import User


class AccountCreationForm(BaseUserCreationForm):
    class Meta:
        model = User
        fields = ('email', 'first_name', 'last_name')


class AccountChangeForm(UserChangeForm):
    class Meta:
        model = User
        exclude = ('groups', 'user_permissions')
