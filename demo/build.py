"""Builds the front page and the browser demo into dist/. Needs requirements.txt installed: python demo/build.py"""
import base64
import gzip
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

import django
from django.template import Context, Engine

ROOT = Path(__file__).resolve().parent.parent
HERE, OUT = ROOT / 'demo', ROOT / 'dist'
DEMO = OUT / 'demo'
sys.path.insert(0, str(ROOT))

# Python for the browser: the npm package, with the checksum npm publishes for it.
PYODIDE = 'https://registry.npmjs.org/pyodide/-/pyodide-314.0.8.tgz'
PYODIDE_SHA512 = '74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=='
PYODIDE_FILES = ['pyodide.mjs', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json']


def add_python():
    with urlopen(PYODIDE, timeout=60) as response:
        data = response.read()
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != PYODIDE_SHA512:
        raise SystemExit('The Pyodide download does not match its checksum.')
    (DEMO / 'pyodide').mkdir()
    with tarfile.open(fileobj=io.BytesIO(data)) as package:
        for name in PYODIDE_FILES:
            (DEMO / 'pyodide' / name).write_bytes(package.extractfile(f'package/{name}').read())


def wanted(name):
    """Leaves out what this app never opens in the browser: translations, maps and the admin's own scripts."""
    if any(part in name for part in ('__pycache__', '.dist-info/', 'contrib/gis/', 'contrib/admin/static/')):
        return False
    return '/locale/' not in name or '/en/' in name or name.endswith('.py')


def add_app():
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(DEMO / 'app.zip', 'w', zipfile.ZIP_DEFLATED) as app:
        # tzdata: a browser has no time zones for Python to read.
        subprocess.check_call([sys.executable, '-m', 'pip', 'download', '-q', '--only-binary', ':all:', '--disable-pip-version-check',
                               '-d', folder, '-r', ROOT / 'requirements.txt', 'tzdata'])
        for file in sorted(Path(folder).glob('*.whl')):
            with zipfile.ZipFile(file) as wheel:
                for name in filter(wanted, wheel.namelist()):
                    app.writestr(name, wheel.read(name))
        for part in ['accounts', 'config', 'templates']:
            for path in sorted((ROOT / part).rglob('*.*')):
                if wanted(name := path.relative_to(ROOT).as_posix()):
                    app.write(path, name)
        app.write(HERE / 'browser.py', 'browser.py')


def add_pages():
    from accounts.management.commands.demo import EXPENSES, PEOPLE
    names = {email.split('@')[0]: f'{first} {last}' for email, first, last, *_ in PEOPLE}
    waiting = []
    for who, amount, what, _, steps in EXPENSES:
        last_step = steps[-1][1] if steps else 'submit'
        if last_step in ('submit', 'approve'):
            waiting.append({'who': names[who], 'amount': amount, 'what': what, 'approved': last_step == 'approve'})
    downloads = [path.read_bytes() for path in DEMO.rglob('*') if path.is_file()]
    size = {'megabytes': round(sum(len(gzip.compress(data)) for data in downloads) / 1e6), 'bytes': sum(map(len, downloads))}
    page = Engine().from_string((HERE / 'index.html').read_text('utf-8'))
    (DEMO / 'index.html').write_text(page.render(Context({'people': PEOPLE, 'waiting': waiting, **size})), 'utf-8')
    for name in ['demo.js', 'demo.css', 'worker.js']:
        shutil.copy(HERE / name, DEMO)
    shutil.copytree(ROOT / 'page', OUT, dirs_exist_ok=True)
    shutil.copytree(ROOT / 'static', OUT / 'static')


if __name__ == '__main__':
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    django.setup()
    shutil.rmtree(OUT, ignore_errors=True)
    DEMO.mkdir(parents=True)
    add_python()
    add_app()
    add_pages()
    print(f'Built {OUT}. Any static server can show it.')
