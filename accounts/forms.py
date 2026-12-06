from django.contrib.auth.forms import BaseUserCreationForm, UserChangeForm
from django import forms
from django.contrib.admin.widgets import FilteredSelectMultiple

from .models import User
from teams.models import Team


class UnlabeledPermissionField(forms.BoundField):
    def label_tag(self, *args, **kwargs):
        # The fieldset and dual-selector column headings already label this control.
        return ''


class ExtraPermissionsWidget(FilteredSelectMultiple):
    def __init__(self, *, inherited, existing, team_name):
        super().__init__('extra permissions', is_stacked=False, attrs={'data-extra-permissions': 'true'})
        self.inherited = inherited
        self.existing = existing
        self.team_name = team_name

    class Media:
        js = ['admin/js/core.js', 'admin/js/SelectBox.js', 'admin/js/SelectFilter2.js',
              'accounts/js/extra_permissions.js']

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        permission_id = str(value)
        if permission_id in self.inherited:
            if permission_id in self.existing:
                label = f'{label} (personal extra; also added through teams)'
            else:
                label = f'{label} (added through teams)'
                selected = True
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if permission_id in self.inherited and permission_id not in self.existing:
            option['attrs']['data-team-grant'] = 'true'
            option['attrs']['disabled'] = True
        return option


class ExtraPermissionsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'user_permissions' not in self.fields:
            return
        field = self.fields['user_permissions']
        field.label = 'Extra permissions'
        field.bound_field_class = UnlabeledPermissionField
        field.help_text = (
            'Team permissions appear on the right, marked “added through teams”, and cannot '
            'be removed here. Personal extras remain removable. Save team changes to refresh the list.'
        )
        team_id = self.data.get(self.add_prefix('team')) if self.is_bound else self.instance.team_id
        try:
            team = Team.objects.filter(pk=team_id, is_active=True).first() if team_id else None
        except (ValueError, TypeError):
            team = None  # The team field reports invalid selections itself.
        inherited = set()
        if team:
            inherited = set(team.groups.filter(permissions__isnull=False).values_list('permissions', flat=True))
        existing = set(self.instance.user_permissions.values_list('pk', flat=True)) if self.instance.pk else set()
        self.unavailable_extras = inherited - existing
        field.widget = ExtraPermissionsWidget(
            inherited={str(pk) for pk in inherited}, existing={str(pk) for pk in existing},
            team_name=team.name if team else '',
        )
        field.widget.choices = field.choices

    def clean_user_permissions(self):
        permissions = self.cleaned_data['user_permissions']
        if any(permission.pk in self.unavailable_extras for permission in permissions):
            raise forms.ValidationError(
                'This permission is already included through the team. No personal extra is needed.'
            )
        return permissions


class AccountCreationForm(ExtraPermissionsMixin, BaseUserCreationForm):
    class Meta:
        model = User
        fields = ('email', 'first_name', 'last_name')


class AccountChangeForm(ExtraPermissionsMixin, UserChangeForm):
    class Meta:
        model = User
        fields = '__all__'
