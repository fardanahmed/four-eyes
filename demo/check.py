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


# Words broken in the middle, and values cut off in their field.
UNREADABLE = r'''() => {
    const found = [], texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), range = document.createRange();
    while (texts.nextNode()) {
        const text = texts.currentNode;
        if (!text.parentElement.checkVisibility()) continue;
        for (const { 0: word, index } of text.data.matchAll(/[\p{L}\p{N}]+/gu)) {
            range.setStart(text, index);
            range.setEnd(text, index + word.length);
            const lines = [...range.getClientRects()].filter(({ width }) => width > 1).map(({ top }) => Math.round(top));
            if (new Set(lines).size > 1) found.push(word);
        }
    }
    const pen = document.createElement('canvas').getContext('2d');
    for (const field of document.querySelectorAll('[type=date], [type=number]')) {
        const { font, fontSize, paddingLeft, paddingRight } = getComputedStyle(field);
        pen.font = font;
        // The calendar sign and the arrows need about one letter.
        const needs = pen.measureText(field.value).width + parseFloat(fontSize);
        if (needs > field.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight)) found.push(field.id);
    }
    return found;
}'''


def check(page, name, shots=None):
    width = page.viewport_size['width']
    found = Axe().run(page)
    assert not found.violations_count, f'{name} at {width}: {found.generate_report()}'
    wide = page.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
    assert wide <= 0, f'{name} is {wide} px too wide at {width}'
    unreadable = page.evaluate(UNREADABLE)
    assert not unreadable, f'{name} at {width}: {unreadable}'
    if shots:
        page.screenshot(path=f'{shots}/{name}-{width}.png', full_page=True)


def walk(browser, address, width, height, shots):
    page = browser.new_page(viewport={'width': width, 'height': height})
    requests, problems = [], []
    page.on('request', lambda request: requests.append(request.url))
    page.on('console', lambda message: problems.append(message.text) if message.type == 'error' else None)
    page.on('pageerror', lambda error: problems.append(str(error)))

    def look(name):
        check(page, name, shots)

    def be(name):
        badge = page.get_by_role('button', name=name)
        badge.click()
        expect(badge).to_have_attribute('aria-pressed', 'true')

    started = time.monotonic()
    page.goto(address)
    expect(page.get_by_role('banner')).to_have_text('Four Eyes')
    expect(page.get_by_role('region', name='Waiting when you start').get_by_role('listitem')).to_have_count(4)
    look('first')
    # The big button picks the first badge, also before Python is there.
    page.get_by_role('button', name='Start the demo').click()
    expect(page.get_by_role('button', name='Amir')).to_have_attribute('aria-pressed', 'true')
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

    # An address from somewhere else. The admin has its own sign-in, which nobody can use here.
    page.evaluate("location.hash = '/admin/'")
    page.get_by_role('button', name='Amir').click()
    expect(page.get_by_role('heading', name='Nobody approves')).to_be_visible()
    expect(page.get_by_role('button', name='Amir')).to_have_attribute('aria-pressed', 'false')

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


def broken(browser, address):
    """One file does not come, after a badge was picked on a phone. The page says so and shows the way to the code."""
    for file in ['worker.js', 'app.zip', 'pyodide.asm.wasm']:
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        asked = []
        page.context.route(f'**/{file}', asked.append)
        page.goto(address)
        badge = page.get_by_role('button', name='Amir')
        badge.click()
        while not asked:
            page.wait_for_timeout(50)
        for route in asked:
            route.fulfill(status=404)
        expect(page.locator('#loading [role=status]'), file).to_contain_text('could not start', timeout=60_000)
        expect(page.get_by_role('link', name='See the code'), file).to_be_visible()
        expect(badge, file).to_be_disabled()
        expect(page.get_by_role('button', name='Start the demo'), file).to_be_hidden()
        page.context.close()


def no_script(browser, address):
    """Nothing here works without JavaScript, so nothing here may look as if it did."""
    context = browser.new_context(viewport={'width': 280, 'height': 653}, java_script_enabled=False)
    page = context.new_page()
    page.goto(address)
    expect(page.locator('noscript p')).to_be_in_viewport()
    expect(page.get_by_role('button')).to_have_count(0)
    expect(page.locator('#loading')).to_be_hidden()
    assert page.evaluate('document.documentElement.scrollWidth') <= 280
    context.close()


def large_letters(playwright, address, shots):
    """An old narrow phone, letters set twice as large in the browser, and somebody who writes Urdu."""
    browser = playwright.chromium.launch(args=['--blink-settings=defaultFontSize=32'])
    page = browser.new_page(viewport={'width': 280, 'height': 653})
    page.goto(address)
    assert page.evaluate('getComputedStyle(document.documentElement).fontSize') == '32px'
    check(page, 'large-first', shots)
    page.get_by_role('button', name='Amir').click()
    page.get_by_role('link', name='Add an expense').click(timeout=180_000)
    page.get_by_label('Amount').fill('1234.50')
    page.get_by_label('Date').fill(page.evaluate("new Date().toLocaleDateString('sv')"))
    page.get_by_label('What was it for?').fill('دفتر کے لیے کاغذ.')
    check(page, 'large-form', shots)
    page.get_by_role('button', name='Send for approval').click()
    # The full stop ends the sentence, so in Urdu it stands to the left of the last letter. The two are always on one line.
    letter, stop = page.get_by_text('دفتر کے لیے').evaluate('''(node) => [2, 1].map((back) => {
        const text = node.firstChild, range = document.createRange(), from = text.data.trimEnd().length - back;
        range.setStart(text, from);
        range.setEnd(text, from + 1);
        return range.getBoundingClientRect().left;
    })''')
    assert stop < letter, f'The full stop is at {stop}, the last letter at {letter}'
    check(page, 'large-detail', shots)
    page.get_by_role('link', name='All expenses').click()
    expect(page.locator('.rows')).to_be_visible()
    check(page, 'large-list', shots)
    browser.close()


if __name__ == '__main__':
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--address')
    options.add_argument('--shots', help='folder for screenshots')
    options = options.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width, height in [(1440, 900), (390, 844)]:
            walk(browser, options.address or serve(), width, height, options.shots)
        address = options.address or serve()
        shared(browser, address)
        broken(browser, address)
        no_script(browser, address)
        browser.close()
        large_letters(playwright, address, options.shots)
    print('The demo works.')
