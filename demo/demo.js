const app = document.getElementById('app');
const badges = [...document.querySelectorAll('[data-email]')];
const loading = document.getElementById('loading');
const firstScreen = [...app.childNodes];
const firstTitle = document.title;

const worker = new Worker('worker.js', { type: 'module' });
const waiting = new Map();
let last = 0;

worker.onerror = (event) => failed(event.message);
worker.onmessage = ({ data }) => {
  if (data.failed) return failed(data.failed);
  if (data.step) {
    loading.querySelector('progress').value = data.step + 1;
    loading.querySelector('p').textContent = loading.dataset[`step${data.step}`];
    if (data.step === 3) loading.querySelector('progress').hidden = true;
    return;
  }
  const { resolve, reject } = waiting.get(data.id);
  waiting.delete(data.id);
  data.error ? reject(new Error(data.error)) : resolve(data);
};

function failed(reason) {
  console.error(reason ?? 'The worker did not load.');
  loading.querySelector('progress').hidden = true;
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
async function show(call) {
  const answer = await call.catch(failed);
  if (!answer) return;
  const { url, html } = answer;
  if (url.startsWith('/login/')) {
    // Logged out. The badges are the way back in, there is no password to type.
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
