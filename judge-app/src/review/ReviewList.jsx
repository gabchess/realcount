import { Link } from '@tanstack/react-router';
import { tierLabels } from '@/followers/labels';

export default function ReviewList({ rows, selected, setSelected, busy }) {
  return <div className="review-list">{rows.length ? rows.map((row) => <article key={row.id} className="review-row"><div><Link to="/followers/$accountId" params={{ accountId: row.id }}>{row.id}</Link><p>{tierLabels[row.tier]} · {row.score} profile {row.score === 1 ? 'point' : 'points'}</p>{!row.eligible && <p className="protected-text">Protected accounts are excluded.</p>}</div>
    <label className="check-label"><input type="checkbox" checked={selected.includes(row.id)} disabled={busy || !row.eligible || row.status !== 'unselected'} onChange={(event) => setSelected((ids) => event.target.checked ? [...ids, row.id] : ids.filter((id) => id !== row.id))} /><span>{row.status === 'unselected' ? 'Select' : row.status === 'approved' ? 'Approved' : 'Practiced'}<span className="sr-only"> {row.id} for practice</span></span></label>
  </article>) : <p>No accounts match this review.</p>}</div>;
}
