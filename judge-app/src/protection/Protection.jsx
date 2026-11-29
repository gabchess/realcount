import { ShieldCheck } from 'lucide-react';
import { utc } from '@/followers/labels';

const rules = { engaged: 'Interacted with the creator', mutual: 'The creator follows this account back', verified: 'Observed verified badge', allowlist: 'Included in the allowlist' };
export default function Protection({ account }) {
  return <section className={`panel ${account.reviewProtected ? 'protection-panel' : ''}`}><h2>{account.reviewProtected && <ShieldCheck className="inline-icon" aria-hidden="true" />}Protection</h2>
    {account.reviewProtected ? <><p className="protection-label">Protected by graph evidence</p>{account.protection.map(({ rule }) => <p key={rule.code}>{rules[rule.code] || rule.label || 'Protection annotation'}</p>)}
      {account.protection.some(({ rule }) => rule.code === 'engaged') && <div className="receipt-list">{account.engagements.map((event) => <article key={`${event.post}:${event.kind}:${event.at}`} className="receipt"><div><strong>{event.kind}</strong><time dateTime={event.at}>{utc(event.at)}</time></div><code>{event.post}</code><p>By {event.owner}</p></article>)}</div>}
      <p className="table-note">This account is excluded from practice.</p></> : <p>No qualifying protection is recorded.</p>}
  </section>;
}
