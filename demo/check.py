"""Walks through the demo in a real browser. Without --address it checks dist/."""
import argparse
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parent.parent / 'dist'


class Quiet(SimpleHTTPRequestHandler):
    # Some Windows machines call .mjs plain text, and a browser will not run that.
    extensions_map = SimpleHTTPRequestHandler.extensions_map | {'.mjs': 'text/javascript'}

    def log_message(self, *args):
        pass


def serve():
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=DIST))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{server.server_port}/'


def walk(browser, address, width, height, shots):
    page = browser.new_page(viewport={'width': width, 'height': height})
    requests, problems = [], []
    page.on('request', lambda request: requests.append(request.url))
    page.on('console', lambda message: problems.append(message.text) if message.type == 'error' else None)
    page.on('pageerror', lambda error: problems.append(str(error)))

    def look(name):
        found = Axe().run(page)
        assert not found.violations_count, f'{name} at {width}: {found.generate_report()}'
        wide = page.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
        assert wide <= 0, f'{name} is {wide} px too wide at {width}'
        if shots:
            page.screenshot(path=f'{shots}/{name}-{width}.png', full_page=True)

    def be(name):
        badge = page.get_by_role('button', name=name)
        badge.click()
        expect(badge).to_have_attribute('aria-pressed', 'true')

    started = time.monotonic()
    page.goto(address)
    expect(page.get_by_role('banner')).to_have_text('Four Eyes')
    expect(page.get_by_role('table', name='Waiting when you start').locator('tbody tr')).to_have_count(4)
    look('first')
    # A badge can be picked before Python is there.
    be('Amir')
    expect(page.get_by_role('heading', name='Expenses')).to_be_visible(timeout=180_000)
    print(f'{width}: ready after {time.monotonic() - started:.1f} s')
    after_loading = len(requests)
    look('list')
    expect(page.locator('.rows li')).to_have_count(3)

    page.get_by_role('link', name='Add an expense').click()
    page.get_by_label('Amount').fill('21.40')
    page.get_by_label('Date').fill(page.evaluate("new Date().toLocaleDateString('sv')"))
    page.get_by_label('What was it for?').fill('Train to the workshop')
    look('form')
    page.get_by_role('button', name='Send for approval').click()
    expect(page.get_by_role('status')).to_have_text('Sent for approval.')
    expect(page.get_by_text('Waiting for someone to decide.')).to_be_visible()

    be('Bilal')
    page.get_by_role('button', name='Reject').click()
    expect(page.get_by_role('status')).to_contain_text('Write a reason')
    look('decide')
    page.get_by_role('button', name='Approve $21.40').click()
    expect(page.get_by_role('status')).to_have_text('Approved.')

    # His own expense: no button, and the reason.
    page.get_by_role('link', name='All expenses').click()
    page.get_by_role('link', name='Team lunch').click()
    expect(page.get_by_text('This is your own expense. Someone else has to decide.')).to_be_visible()
    expect(page.locator('#app').get_by_role('button', name='Approve')).to_have_count(0)
    look('own')

    # Amir may not see that page, so he lands on his list.
    be('Amir')
    expect(page.get_by_role('heading', name='Expenses')).to_be_visible()

    be('Noor')
    page.get_by_role('navigation', name='Filter by status').get_by_role('link', name='approved').click()
    page.get_by_role('link', name='Train to the workshop').click()
    page.get_by_role('button', name='as paid back').click()
    expect(page.get_by_role('status')).to_have_text('Reimbursed.')
    expect(page.locator('.history li')).to_have_count(3)
    look('paid')

    page.go_back()
    expect(page.locator('.rows')).to_be_visible()
    page.get_by_role('button', name='Log out').click()
    expect(page.get_by_role('heading', name='Nobody approves')).to_be_visible()

    host = urlsplit(address).netloc
    assert {urlsplit(url).netloc for url in requests} <= {host, ''}, f'Other hosts were asked: {requests}'
    assert len(requests) == after_loading, f'Asked the network after loading: {requests[after_loading:]}'
    assert not problems, problems
    page.close()


def shared(browser, address):
    """A link in a chat shows a title, a sentence and a picture."""
    page = browser.new_page()
    page.goto(address)
    tags = {name: page.locator(f'meta[property="og:{name}"]').get_attribute('content') for name in ['title', 'description', 'url', 'image']}
    assert all(tags.values()), tags
    picture = page.request.get(address + tags['image'].rsplit('/', 1)[1])
    assert picture.headers['content-type'] == 'image/png', picture.status


if __name__ == '__main__':
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--address')
    options.add_argument('--shots', help='folder for screenshots')
    options = options.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width, height in [(1440, 900), (390, 844)]:
            walk(browser, options.address or serve(), width, height, options.shots)
        shared(browser, options.address or serve())
        browser.close()
    print('The demo works.')
