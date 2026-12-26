"""Reads the front page and walks through the demo in a real browser. Without --address it checks dist/."""
import argparse
import re
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / 'dist'


class Quiet(SimpleHTTPRequestHandler):
    # Some Windows machines call .mjs plain text, and a browser will not run that.
    extensions_map = SimpleHTTPRequestHandler.extensions_map | {'.mjs': 'text/javascript'}

    def log_message(self, *args):
        pass


def serve():
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=DIST))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{server.server_port}/'


# Words broken in the middle or cut off at the side, and values cut off in their field.
UNREADABLE = r'''() => {
    const found = [], texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), range = document.createRange();
    while (texts.nextNode()) {
        const text = texts.currentNode;
        if (!text.parentElement.checkVisibility()) continue;
        for (const { 0: word, index } of text.data.matchAll(/[\p{L}\p{N}]+/gu)) {
            range.setStart(text, index);
            range.setEnd(text, index + word.length);
            const parts = [...range.getClientRects()].filter(({ width }) => width > 1);
            if (new Set(parts.map(({ top }) => Math.round(top))).size > 1 || parts.some(({ left, right }) => left < 0 || right > innerWidth)) found.push(word);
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

# What a finger misses: under 44 px wide or high. Asked above and below the middle, because links in two lines can cover each other.
SMALL = '''() => {
    const found = [...document.querySelectorAll('a:not(.badges p a), button, input:not([type=hidden]), select, textarea')].filter((each) => {
        if (!each.checkVisibility()) return false;
        each.scrollIntoView({ block: 'center' });
        const { left, top, width, height } = each.getClientRects()[0];
        return width < 43.5 || [-21.5, 21.5].some((away) => !each.contains(document.elementFromPoint(left + width / 2, top + height / 2 + away)));
    });
    scrollTo(0, 0);
    return found.map((each) => each.innerText || each.id);
}'''


def check(page, name, shots=None):
    width = page.viewport_size['width']
    found = Axe().run(page)
    assert not found.violations_count, f'{name} at {width}: {found.generate_report()}'
    wide = page.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
    assert wide <= 0, f'{name} is {wide} px too wide at {width}'
    unreadable = page.evaluate(UNREADABLE)
    assert not unreadable, f'{name} at {width}: {unreadable}'
    if width < 600:
        small = page.evaluate(SMALL)
        assert not small, f'{name} at {width}, too small for a finger: {small}'
    if shots:
        page.screenshot(path=f'{shots}/{name}-{width}.png', full_page=True)


def watched(browser, width, height, requests):
    """A page that remembers what it asked for and what went wrong."""
    page, problems = browser.new_page(viewport={'width': width, 'height': height}), []
    page.on('request', lambda request: requests.append(request.url))
    page.on('console', lambda message: problems.append(message.text) if message.type == 'error' else None)
    page.on('pageerror', lambda error: problems.append(str(error)))
    return page, problems


def front(browser, address, width, height, shots):
    """The slip answers to its button, and the page quotes the app and its demo word for word."""
    requests = []
    page, problems = watched(browser, width, height, requests)
    page.goto(address)
    button, slip = page.locator('.next'), page.locator('.slip')
    names, notes = slip.locator('.line'), slip.get_by_role('status')
    first = ['Refused. Amir can’t approve his own expense.', 'Only an approved expense can be paid.']
    expect(names).to_have_text(['Amir Shah', ''])
    expect(notes).to_have_text(first)
    expect(notes.first.locator('span')).to_have_css('opacity', '1')
    assert names.locator('s').evaluate('(name) => parseFloat(getComputedStyle(name, "::after").height) > 0'), 'The name is not struck out.'
    box = button.bounding_box()
    assert box['y'] + box['height'] <= min(height, 760), 'The main button is not on the first screen.'
    check(page, 'front', shots)

    time_of_day = r'\d{1,2} \w+ \d{4}, \d\d:\d\d$'
    button.click()
    expect(names).to_have_text(['Bilal Khan', ''])
    expect(notes).to_have_text([re.compile(rf'^Approved\. {time_of_day}'), 'Waiting to be paid back.'])
    expect(button).to_have_text('Let Noor from accounts pay it')
    # The first time it plays by itself. A press is answered at once.
    expect(notes.first.locator('span')).to_have_css('opacity', '1', timeout=1800)
    button.press('Enter')
    expect(names).to_have_text(['Bilal Khan', 'Noor Ahmed'])
    expect(notes.last).to_have_text(re.compile(rf'^Paid back\. {time_of_day}'))
    check(page, 'front-paid')
    button.click()
    expect(names).to_have_text(['Amir Shah', ''])
    expect(notes).to_have_text(first)

    source = ''.join((ROOT / 'accounts' / file).read_text('utf-8') for file in ['models.py', 'management/commands/demo.py'])
    said = page.locator('q, .lost p + p, .slip .what').all_inner_texts() + [page.locator('.sum').inner_text().strip('$')]
    assert len(said) == 6 and all(words in source for words in said), said
    links = page.locator('.door li a').evaluate_all('(all) => all.map((link) => link.search)')
    assert links == [f'?as={email}' for email in re.findall(r"^    \('(\w+)@", source, re.M)], links
    page.emulate_media(reduced_motion='reduce')
    assert not page.evaluate('document.getAnimations().length'), 'Something moves for people who asked for less of it.'
    page.locator('img').scroll_into_view_if_needed()
    page.wait_for_function('document.querySelector("img").naturalWidth')
    assert not problems, problems
    assert not [url for url in requests if '/demo/' in url], 'The demo is loaded before anybody asks for it.'
    page.close()


def walk(browser, address, width, height, shots):
    requests = []
    page, problems = watched(browser, width, height, requests)

    def look(name):
        check(page, name, shots)

    def be(name):
        badge = page.get_by_role('button', name=name)
        badge.click()
        expect(badge).to_have_attribute('aria-pressed', 'true')
        # The answer puts a new page in place. A click in that moment hits neither the old one nor the new one.
        expect(page.locator('#app')).to_contain_text(f'{name.lower()}@example.com')

    started = time.monotonic()
    page.goto(address)
    expect(page.get_by_role('banner')).to_have_text('Four Eyes')
    expect(page.get_by_role('region', name='Waiting when you start').get_by_role('listitem')).to_have_count(5)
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
    approved = page.get_by_role('navigation', name='Filter by status').get_by_role('link', name='approved')
    approved.click()
    expect(approved).to_have_attribute('aria-current', 'true')
    page.get_by_role('link', name='Train to the workshop').click()
    page.get_by_role('button', name='as paid back').click()
    expect(page.get_by_role('status')).to_have_text('Paid back.')
    expect(page.locator('.history b')).to_have_text(['Submitted', 'Approved', 'Paid back'])
    look('paid')

    # She entered this one for Sana, so she can't pay it either.
    page.go_back()
    page.get_by_role('link', name='Courier to the trade fair').click()
    expect(page.get_by_text('You entered this expense. Someone else has to pay it.')).to_be_visible()
    expect(page.get_by_role('button', name='as paid back')).to_have_count(0)
    look('entered')

    page.go_back()
    expect(page.locator('.rows')).to_be_visible()
    page.get_by_role('button', name='Log out').click()
    expect(page.get_by_role('heading', name='Be Amir first')).to_be_visible()

    # An address from somewhere else. The admin has its own sign-in, which nobody can use here.
    page.evaluate("location.hash = '/admin/'")
    page.get_by_role('button', name='Amir').click()
    expect(page.get_by_role('heading', name='Be Amir first')).to_be_visible()
    expect(page.get_by_role('button', name='Amir')).to_have_attribute('aria-pressed', 'false')

    host = urlsplit(address).netloc
    assert {urlsplit(url).netloc for url in requests} <= {host, ''}, f'Other hosts were asked: {requests}'
    assert len(requests) == after_loading, f'Asked the network after loading: {requests[after_loading:]}'
    assert not problems, problems
    page.close()


def opened_as(browser, address):
    """The front page says how much the demo loads, and opens it as the person that was picked there."""
    page = browser.new_page()
    page.goto(address)
    said = page.locator('.door .small').inner_text()
    page.get_by_role('link', name='Be Bilal').click()
    size = re.search(r'about \d+ MB', page.locator('#loading').get_attribute('data-failed'))[0]
    assert size in said, f'The demo loads {size}. The front page says: {said}'
    expect(page.get_by_role('button', name='Bilal')).to_have_attribute('aria-pressed', 'true')
    expect(page.get_by_role('button', name='Start the demo')).to_be_hidden()
    expect(page.locator('#app')).to_contain_text('bilal@example.com', timeout=180_000)
    page.close()


def shared(browser, address):
    """A link in a chat shows a title, a sentence and a picture."""
    page = browser.new_page()
    for path in ['', 'demo/']:
        page.goto(address + path)
        tags = {name: page.locator(f'meta[property="og:{name}"]').get_attribute('content') for name in ['title', 'description', 'url', 'image']}
        assert all(tags.values()), tags
        assert tags['url'].endswith(f'/four-eyes/{path}'), tags
        picture = page.request.get(address + tags['image'].rsplit('/', 1)[1])
        assert picture.headers['content-type'] == 'image/png', picture.status


def broken(browser, address):
    """One file does not come, after a badge was picked on a phone. The page says so and shows the way to the code."""
    for file in ['worker.js', 'app.zip', 'pyodide.asm.wasm']:
        page = browser.new_page(viewport={'width': 390, 'height': 844})
        asked = []
        page.context.route(f'**/{file}', asked.append)
        page.goto(address + 'demo/')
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
    page.goto(address + 'demo/')
    expect(page.locator('noscript p')).to_be_in_viewport()
    expect(page.locator('#loading')).to_be_hidden()
    for path in ['demo/', '']:
        page.goto(address + path)
        expect(page.get_by_role('button')).to_have_count(0)
        assert page.evaluate('document.documentElement.scrollWidth') <= 280
    context.close()


def still(browser, address, width):
    """The real letters come after the first picture of the page. Nothing may jump when they do."""
    page, held = browser.new_page(viewport={'width': width, 'height': 844}), []
    page.route('**/*.woff2', held.append)
    page.goto(address, wait_until='commit')
    page.wait_for_function('performance.getEntriesByName("first-contentful-paint").length')
    page.route('**/*.woff2', lambda route: route.continue_())
    for route in held:
        route.continue_()
    page.wait_for_load_state()
    came, jump = page.evaluate('''async () => {
        await document.fonts.ready;
        let sum = 0;
        new PerformanceObserver((list) => list.getEntries().forEach(({ value }) => { sum += value; })).observe({ type: 'layout-shift', buffered: true });
        await new Promise((done) => setTimeout(done, 500));
        return [document.fonts.check('1em Gabarito, Signature'), sum];
    }''')
    assert held and came, f'The real letters never came at {width}, so nothing could jump.'
    assert jump < 0.05, f'The page jumps by {jump} at {width}.'
    page.close()


def other_letters(browser, address):
    """Gabarito has no Urdu. What stands in for it must leave those letters to the fonts behind it, or they stay as they are for good."""
    page = browser.new_page()
    for path in ['', 'demo/']:
        page.goto(address + path)
        drawn = page.evaluate("""document.fonts.load('1em "Gabarito stand-in"', 'کاغذşж').then((faces) => faces.length)""")
        assert not drawn, f'On /{path} the stand-in draws letters that Gabarito does not have.'
    page.close()


def large_letters(playwright, address, shots):
    """An old narrow phone, letters set twice as large in the browser, and somebody who writes Urdu."""
    browser = playwright.chromium.launch(args=['--blink-settings=defaultFontSize=32'])
    page = browser.new_page(viewport={'width': 280, 'height': 653})
    page.goto(address)
    assert page.evaluate('getComputedStyle(document.documentElement).fontSize') == '32px'
    check(page, 'large-front', shots)
    page.goto(address + 'demo/')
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
            front(browser, options.address or serve(), width, height, options.shots)
            walk(browser, (options.address or serve()) + 'demo/', width, height, options.shots)
        address = options.address or serve()
        opened_as(browser, address)
        shared(browser, address)
        broken(browser, address)
        no_script(browser, address)
        for width in [360, 389, 390, 412]:
            still(browser, address, width)
        other_letters(browser, address)
        browser.close()
        for engine in [playwright.firefox, playwright.webkit]:
            print(engine.name, end=' ')
            browser = engine.launch()
            walk(browser, address + 'demo/', 390, 844, None)
            browser.close()
        large_letters(playwright, address, options.shots)
    print('The front page and the demo work.')
