import { Link } from '@tanstack/react-router';
import { ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import FeatureTable from './FeatureTable';
import { tierLabels, number } from '@/followers/labels';

export default function GroupDetails({ id }) {
  const query = useGraphQuery('group', { id });
  const group = query.data;
  return <QueryState query={query} empty="Group not found">{group && <div className="page-stack"><Link to="/groups" className="back-link">Back to groups</Link><div className="page-heading"><div><h1>{group.size} look-alike followers</h1><p>{number(group.pair_count)} pairs sharing at least two kinds of profile details</p></div>{group.members[0] && <Button asChild><Link to="/followers/$accountId" params={{ accountId: group.members[0].id }} search={{ group: id }}>Inspect {group.members[0].id}</Link></Button>}</div>
    <section className="panel"><h2>Shared feature evidence</h2><FeatureTable features={group.features} pairs /><p className="table-note">A batch means these fictional profiles were recorded together.</p></section>
    <section className="panel"><h2>Group members</h2><div className="member-list">{group.members.map((account) => <div className="member-row" key={account.id}><Link to="/followers/$accountId" params={{ accountId: account.id }} search={{ group: id }}><strong>{account.id}</strong><span>@{account.username}</span></Link><span className={account.tier === 'protected' ? 'protected-badge' : 'tier-label'}>{account.tier === 'protected' && <ShieldCheck aria-hidden="true" />}{tierLabels[account.tier]}</span><span>{account.score} profile points</span></div>)}</div></section>
    <details className="panel"><summary>Group method</summary><p>Each pair shares at least two feature families. Removing one member leaves the group connected.</p><code className="break-all">{group.id}</code></details>
  </div>}</QueryState>;
}
