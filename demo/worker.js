import { loadPyodide } from './pyodide/pyodide.mjs';

// Counts what arrives, Pyodide's own downloads too, so the bar shows the real state on a slow line.
const load = self.fetch;
let loaded = 0;
self.fetch = async (...request) => {
  const response = await load(...request);
  const count = new TransformStream({
    transform(chunk, controller) {
      postMessage({ loaded: (loaded += chunk.length) });
      controller.enqueue(chunk);
    },
  });
  return new Response(response.body.pipeThrough(count), response);
};

const starting = (async () => {
  const zip = fetch('app.zip').then((response) => {
    if (!response.ok) throw new Error(`app.zip: ${response.status}`);
    return response.arrayBuffer();
  });
  const python = await loadPyodide();
  python.unpackArchive(await zip, 'zip', { extractDir: '/app' });
  python.runPython('import sys; sys.path.insert(0, "/app")');
  postMessage({ step: 'starting' });
  const app = python.pyimport('browser');
  app.start(Intl.DateTimeFormat().resolvedOptions().timeZone);
  postMessage({ step: 'ready' });
  return app;
})();
starting.catch((error) => postMessage({ failed: String(error) }));

onmessage = async ({ data: { id, name, args } }) => {
  try {
    const answer = (await starting)[name](...args);
    const [status, url, html] = answer.toJs();
    answer.destroy();
    postMessage({ id, status, url, html });
  } catch (error) {
    postMessage({ id, error: String(error) });
  }
};
