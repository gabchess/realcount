import { utc } from '@/followers/labels';

export default function PracticeHistory({ history }) {
  if (!history.length) return null;
  return <section className="panel"><h2>Practice history</h2><div className="history-list">{[...history].reverse().map((entry) => <article key={entry.id}><h3>{entry.id}</h3><p>Approved: {utc(entry.approvedAt)}</p>{entry.steps.map((step) => <p key={step.kind}><strong>{step.kind === 'simulated_block' ? 'Simulated block' : 'Simulated unblock'}</strong> · {utc(step.at)}</p>)}</article>)}</div></section>;
}
