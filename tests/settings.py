"""Production database behavior with assets served by StaticLiveServerTestCase."""
from config.settings import *  # noqa: F403

# The live test server serves files through finders, which do not resolve the
# hashed names produced by production's manifest storage.
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
