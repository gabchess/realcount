import init from '@relate/relate-wasm';
import wasmUrl from '@relate/relate-wasm/relate_bg.wasm?url';
import reconstructGraph from './reconstructGraph.js';

export default async function importGraph(progress) {
  progress('Loading Relate', 0);
  await init({ module_or_path: wasmUrl });
  const response = await fetch('/graph-fixture.json');
  if (!response.ok) throw new Error('The graph download failed. Try loading it again.');
  const bytes = await response.arrayBuffer();
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), (b) => b.toString(16).padStart(2, '0')).join('');
  if (digest !== '935e1d951474fdb2b414510160819b9a3c569f3f43a2303ef44703528a4c6ffc') throw new Error('The graph file did not match its verified export.');
  const { results: source } = JSON.parse(new TextDecoder().decode(bytes));
  return reconstructGraph(source, progress);
}
