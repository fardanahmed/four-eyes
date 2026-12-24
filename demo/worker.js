import { loadPyodide } from './pyodide/pyodide.mjs';

const failed = (error) => postMessage({ failed: String(error) });

// Counts what arrives, Pyodide's own downloads too, so the bar shows the real state on a slow line.
// Pyodide waits for ever when a file does not come, or only half of it. So that is reported here.
const load = self.fetch;
let loaded = 0;
self.fetch = async (...request) => {
  try {
    const response = await load(...request);
    if (!response.ok) throw new Error(`${response.url}: ${response.status}`);
    const reader = response.body.getReader();
    const counted = new ReadableStream({
      async pull(controller) {
        const { done, value } = await reader.read().catch((error) => {
          failed(error);
          throw error;
        });
        if (done) return controller.close();
        postMessage({ loaded: (loaded += value.length) });
        controller.enqueue(value);
      },
    });
    return new Response(counted, response);
  } catch (error) {
    failed(error);
    throw error;
  }
};

const starting = (async () => {
  const zip = fetch('app.zip').then((response) => response.arrayBuffer());
  const python = await loadPyodide();
  python.unpackArchive(await zip, 'zip', { extractDir: '/app' });
  python.runPython('import sys; sys.path.insert(0, "/app")');
  postMessage({ step: 'starting' });
  const app = python.pyimport('browser');
  app.start(Intl.DateTimeFormat().resolvedOptions().timeZone);
  postMessage({ step: 'ready' });
  return app;
})();
starting.catch(failed);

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
