import { useEffect, useState } from 'react';
import { useNavigate } from '@tanstack/react-router';
import { Button } from '@/components/ui/button';
import { useGraph } from '@/graph/GraphProvider';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import ReviewList from './ReviewList';
import PracticeHistory from './PracticeHistory';
import ActionError from './ActionError';

export default function Review({ accountId = '' }) {
  const { client } = useGraph();
  const navigate = useNavigate();
  const [offset, setOffset] = useState(0), [input, setInput] = useState(accountId), [selected, setSelected] = useState([]), [pending, setPending] = useState(null), [message, setMessage] = useState(''), [error, setError] = useState(null);
  const busy = pending !== null;
  const query = useGraphQuery('review', { offset, accountId });
  const plan = query.data;
  useEffect(() => { setSelected([]); }, [plan?.token]);
  async function act(op) {
    if (busy) return;
    setPending(op); setError(null); setMessage('');
    try { const result = await client.request(op, { ids: selected, token: plan.token }); setSelected([]); setMessage(op === 'approve' ? `Approved ${result.approved.length} account${result.approved.length === 1 ? '' : 's'} for practice.` : `Practiced with ${result.simulated} account${result.simulated === 1 ? '' : 's'}. Real removals: ${result.realRemovals}.`); query.reload(); }
    catch (failure) { setError({ op, message: failure.message }); }
    finally { setPending(null); }
  }
  return <div className="page-stack"><div className="page-heading"><h1>Review for practice</h1></div>
    <form className="review-search" onSubmit={(event) => { event.preventDefault(); navigate({ to: '/review', search: input.trim() ? { account: input.trim() } : {} }); }}><label className="field-label">Account ID<input value={input} onChange={(event) => setInput(event.target.value)} maxLength={100} /></label><Button variant="outline" type="submit">Find account</Button>{accountId && <Button variant="ghost" onClick={() => navigate({ to: '/review', search: {} })} type="button">Show all</Button>}</form>
    {message && <p className="notice success-notice" role="status">{message}</p>}
    <QueryState query={query}>{plan && <><section className="panel"><div className="section-heading"><h2>Choose accounts</h2><span>{plan.protected} protected followers excluded</span></div><ReviewList rows={plan.rows} selected={selected} setSelected={setSelected} busy={busy} />
      <div className="pagination"><Button variant="outline" disabled={busy || offset === 0} onClick={() => setOffset(Math.max(0, offset - plan.pageSize))}>Previous</Button><span>{plan.total ? `${offset + 1} to ${Math.min(offset + plan.pageSize, plan.total)} of ${plan.total}` : '0 accounts'}</span><Button variant="outline" disabled={busy || offset + plan.pageSize >= plan.total} onClick={() => setOffset(offset + plan.pageSize)}>Next</Button></div></section>
      <section className="panel page-stack"><div><h2>Selected account IDs</h2><p className="selected-ids">{selected.length ? selected.join(', ') : 'No accounts selected.'}</p></div>
      <div className="action-state"><Button className="self-start" onClick={() => act('approve')} disabled={busy || !selected.length} variant={plan.pending ? 'outline' : 'default'}>{pending === 'approve' ? 'Saving...' : 'Approve selected for practice'}</Button><ActionError error={error?.op === 'approve' ? error.message : null} onReload={() => { setError(null); query.reload(); }} /></div>
      <div className="queue"><div><h2>Practice queue</h2><p>{plan.pending} approved. Real removals: 0.</p></div><div className="action-state"><Button variant={plan.pending ? 'default' : 'outline'} onClick={() => act('simulate')} disabled={busy || !plan.pending}>{pending === 'simulate' ? 'Working...' : 'Run practice'}</Button><ActionError error={error?.op === 'simulate' ? error.message : null} onReload={() => { setError(null); query.reload(); }} /></div></div><p>Practice records a simulated block and unblock. Follow relationships stay unchanged.</p></section>
      <PracticeHistory history={plan.history} /></>}</QueryState>
  </div>;
}
