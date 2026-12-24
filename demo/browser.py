"""Runs the app inside a web page. Django's test client stands in for the network, the rest is the real thing."""
import os
from io import StringIO
from zoneinfo import ZoneInfo

client = None


def start(time_zone):
    global client
    try:
        ZoneInfo(time_zone)
    except Exception:
        time_zone = 'UTC'
    os.environ.update(
        DJANGO_SETTINGS_MODULE='config.settings', ALLOWED_HOSTS='localhost', TIME_ZONE=time_zone,
        # The browser's event loop is always running. There is one thread, so nothing can get in between.
        DJANGO_ALLOW_ASYNC_UNSAFE='1',
    )

    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from django.test import Client

    # Python in the browser has no OpenSSL, which the normal hashers need. Nobody types a password here.
    settings.PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
    call_command('migrate', verbosity=0)
    call_command('demo', stdout=StringIO())
    settings.DEBUG = False  # the app's own error pages, not the debug ones
    client = Client(enforce_csrf_checks=True, raise_request_exception=False, SERVER_NAME='localhost')


def visit(method, path, body=''):
    if method == 'POST':
        response = client.post(path, body, content_type='application/x-www-form-urlencoded', follow=True)
    else:
        response = client.get(path, follow=True)
    query = response.request['QUERY_STRING']
    url = response.request['PATH_INFO'] + (f'?{query}' if query else '')
    return response.status_code, url, response.content.decode()


def become(email, path):
    """Sign in as one of the demo people and stay on the page, if they may see it."""
    from accounts.models import CustomUser
    client.force_login(CustomUser.objects.get(email=email))
    answer = visit('GET', path)
    return answer if answer[0] == 200 else visit('GET', '/expenses/')
