import { LoaderCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useGraph } from './GraphProvider';

export default function GraphGate({ children }) {
  const graph = useGraph();
  if (graph.status === 'ready') return children;
  return <section className="panel graph-status" aria-live="polite" aria-busy={graph.status === 'loading'}>
    {graph.status === 'error' ? <><h2>The demo graph could not load</h2><p>{graph.error}</p><Button onClick={graph.reset}>Retry</Button></> : <>
      <LoaderCircle className="loading-icon" aria-hidden="true" /><h2>{graph.label}</h2><progress max="1" value={graph.progress} aria-label="Graph loading progress" /><p>The fictional graph opens in this browser.</p>
    </>}
  </section>;
}
