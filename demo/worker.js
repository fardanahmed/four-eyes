import { loadPyodide } from './pyodide/pyodide.mjs';

const starting = (async () => {
  const zip = fetch('app.zip').then((response) => {
    if (!response.ok) throw new Error(`app.zip: ${response.status}`);
    return response.arrayBuffer();
  });
  const python = await loadPyodide();
  postMessage({ step: 1 });
  python.unpackArchive(await zip, 'zip', { extractDir: '/app' });
  python.runPython('import sys; sys.path.insert(0, "/app")');
  postMessage({ step: 2 });
  const app = python.pyimport('browser');
  app.start(Intl.DateTimeFormat().resolvedOptions().timeZone);
  postMessage({ step: 3 });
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
