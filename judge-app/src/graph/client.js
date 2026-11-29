export default function createGraphClient(onProgress, onFailure) {
  const worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' });
  const pending = new Map();
  let nextId = 0;
  let closed = false;
  function close(reason = 'The demo was reset.') {
    closed = true;
    worker.terminate();
    for (const request of pending.values()) { clearTimeout(request.timer); request.reject(new Error(reason)); }
    pending.clear();
  }
  worker.onmessage = ({ data }) => {
    if ('progress' in data) { onProgress(data); return; }
    const request = pending.get(data.id);
    if (!request) return;
    clearTimeout(request.timer);
    pending.delete(data.id);
    if (data.error) request.reject(new Error(data.error)); else request.resolve(data.result);
  };
  worker.onerror = () => { close('The graph stopped responding. Reset the demo to try again.'); onFailure(new Error('The graph stopped responding.')); };
  return {
    close,
    request(op, args = {}) {
      if (closed) return Promise.reject(new Error('Reset the demo before continuing.'));
      return new Promise((resolve, reject) => {
        const id = ++nextId;
        const timer = setTimeout(() => { close('The graph took too long to respond.'); onFailure(new Error('The graph took too long to respond.')); }, op === 'init' ? 90000 : 15000);
        pending.set(id, { resolve, reject, timer });
        worker.postMessage({ id, op, args });
      });
    },
  };
}
