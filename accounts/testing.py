"""Test setup only; expected outcomes belong in individual scenarios."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from contextlib import contextmanager

from django.contrib.auth import get_user_model

PASSWORD = 'A-real-test-password-719!'
PROJECT = Path(__file__).resolve().parent.parent


def create_account(email='alex@example.com', **fields):
    return get_user_model().objects.create_user(
        email, PASSWORD, first_name='Alex', last_name='Rivera', **fields,
    )


def run_django(code, *, environment='staging', variables=None, database=None):
    """Use a fresh process so imported settings and ambient environment cannot leak."""
    env = {key: value for key, value in os.environ.items()
           if key not in {'APP_ENV', 'DJANGO_SECRET_KEY', 'DJANGO_ALLOWED_HOSTS',
                          'DJANGO_SETTINGS_MODULE'}}
    env['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    if environment is not None:
        env['APP_ENV'] = environment
    env.update(variables or {})
    setup = ''
    if database is not None:
        setup = (
            'import django\nfrom django.conf import settings\n'
            f'settings.DATABASES["default"]["NAME"] = {str(database)!r}\n'
            'django.setup()\n'
        )
    return subprocess.run(
        [sys.executable, '-c', setup + code], cwd=PROJECT, env=env,
        capture_output=True, text=True, timeout=60,
    )


@contextmanager
def temporary_database():
    with tempfile.TemporaryDirectory() as directory:
        yield Path(directory) / 'scenario.sqlite3'
