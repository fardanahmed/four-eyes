const app = document.getElementById('app');
const badges = [...document.querySelectorAll('[data-email]')];
const start = document.getElementById('start');
const loading = document.getElementById('loading');
const bar = loading.querySelector('progress');
const firstScreen = [...app.childNodes];
const firstTitle = document.title;

const worker = new Worker('worker.js', { type: 'module' });
const waiting = new Map();
let last = 0;

worker.onerror = (event) => stopped(event.message);
worker.onmessage = ({ data }) => {
  if (data.failed) return stopped(data.failed);
  if (data.loaded) {
    bar.value = data.loaded;
    return;
  }
  if (data.step) {
    loading.querySelector('p').textContent = loading.dataset[data.step];
    bar.hidden = data.step === 'ready';
    return;
  }
  const { resolve, reject } = waiting.get(data.id);
  waiting.delete(data.id);
  if (data.error) reject(new Error(data.error));
  else resolve(data);
};

/** Without the worker no badge does anything any more. */
function stopped(reason) {
  [start, ...badges].forEach((button) => (button.disabled = true));
  failed(reason);
}

function failed(reason) {
  console.error(reason ?? 'The worker did not load.');
  // Back to the first screen with nobody signed in, so the message and the link to the code are there to see.
  press();
  app.replaceChildren(...firstScreen);
  bar.hidden = true;
  loading.querySelector('p').textContent = loading.dataset.failed;
}

const call = (name, ...args) =>
  new Promise((resolve, reject) => {
    waiting.set(++last, { resolve, reject });
    worker.postMessage({ id: last, name, args });
  });

const press = (email) => badges.forEach((badge) => badge.setAttribute('aria-pressed', badge.dataset.email === email));
const here = () => location.hash.slice(1) || '/expenses/';

/** Puts a page from Django in place, the way following a link would. */
async function show(request) {
  const answer = await request.catch(failed);
  if (!answer) return;
  const { url, html } = answer;
  if (/^\/(admin\/)?login\//.test(url)) {
    // Logged out, or an address that needs another sign-in. The badges are the way back in, there is no password to type.
    press();
    document.title = firstTitle;
    app.replaceChildren(...firstScreen);
    history.replaceState(null, '', '#');
  } else {
    const page = new DOMParser().parseFromString(html, 'text/html');
    for (const link of page.querySelectorAll('a[href]')) {
      const to = new URL(link.getAttribute('href'), `http://localhost${url}`);
      if (to.host === 'localhost') link.setAttribute('href', `#${to.pathname}${to.search}`);
    }
    document.title = page.title;
    app.replaceChildren(...page.body.childNodes);
    if (here() !== url) history.pushState(null, '', `#${url}`);
  }
  scrollTo(0, 0);
  const news = app.querySelector('[role=status].note, h1');
  news.tabIndex = -1;
  news.focus({ preventScroll: true });
}

for (const badge of badges) {
  badge.onclick = () => {
    press(badge.dataset.email);
    show(call('become', badge.dataset.email, here()));
  };
}

start.onclick = () => badges[0].click();
// The front page opens the demo as one of the four: ?as=amir
const as = new URLSearchParams(location.search).get('as');
badges.find((badge) => badge.dataset.email.startsWith(`${as}@`))?.click();

addEventListener('hashchange', () => {
  if (badges.some((badge) => badge.getAttribute('aria-pressed') === 'true')) show(call('visit', 'GET', here()));
});

app.addEventListener('submit', (event) => {
  event.preventDefault();
  const { target: form, submitter } = event;
  const action = submitter?.getAttribute('formaction') ?? form.getAttribute('action') ?? here();
  const body = new URLSearchParams(new FormData(form)).toString();
  // One press is one request, as long as the answer is not here.
  form.querySelectorAll('button').forEach((button) => (button.disabled = true));
  show(call('visit', form.method.toUpperCase(), action, body));
});
