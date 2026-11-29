import { useState } from 'react';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import FeatureTable from './FeatureTable';
import PairGraph from './PairGraph';

export default function PairEvidence({ account }) {
  const [choice, setChoice] = useState('');
  const peer = account.peers.some((row) => row.id === choice) ? choice : account.peers[0]?.id;
  const query = useGraphQuery('pair', { id: account.id, peer: peer || '' });
  if (!account.peers.length) return null;
  return <section className="panel page-stack"><h2>Compare shared features</h2><label className="field-label">Compare with<select value={peer} onChange={(event) => setChoice(event.target.value)}>{account.peers.map((row) => <option key={row.id} value={row.id}>{row.id}</option>)}</select></label>
    <QueryState query={query}>{query.data && <><FeatureTable features={query.data} /><PairGraph id={account.id} peer={peer} features={query.data} /></>}</QueryState>
  </section>;
}
