import { Link } from '@tanstack/react-router';
import { Button } from '@/components/ui/button';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import Protection from '@/protection/Protection';
import PairEvidence from '@/groups/PairEvidence';
import Signals from './Signals';
import { tierLabels, utc } from './labels';

export default function AccountDetails({ id, group }) {
  const query = useGraphQuery('account', { id });
  const account = query.data;
  return <QueryState query={query} empty="Account not found">{account && <div className="page-stack">
    {group ? <Link className="back-link" to="/groups/$groupId" params={{ groupId: group }}>Back to group</Link> : <Link className="back-link" to="/">Back to overview</Link>}
    <div className="page-heading"><div><h1>{account.id}</h1><p>@{account.username}</p></div><Button asChild><Link to="/review" search={account.reviewProtected ? {} : { account: account.id }}>{account.reviewProtected ? 'Try a review' : 'Review this account'}</Link></Button></div>
    <div className="two-column"><Protection account={account} /><Signals account={account} /></div>
    {!!account.groups.length && <section className="panel"><h2>Group membership</h2><div className="group-links">{account.groups.map((item) => <Link key={item.id} to="/groups/$groupId" params={{ groupId: item.id }}>{item.size} members</Link>)}</div></section>}
    <PairEvidence account={account} />
    <details className="panel"><summary>Profile observations</summary><dl className="observation-list"><dt>Tier</dt><dd>{tierLabels[account.tier]}</dd><dt>Last observed post</dt><dd>{utc(account.last_post_at)}</dd><dt>Posts</dt><dd>{account.posts ?? 'Unknown'}</dd><dt>Followers</dt><dd>{account.followers ?? 'Unknown'}</dd><dt>Following</dt><dd>{account.following ?? 'Unknown'}</dd><dt>Bio</dt><dd>{account.bio === '' ? 'Empty bio' : account.bio ?? 'Unknown'}</dd><dt>Private profile</dt><dd>{account.protected === true ? 'Yes' : account.protected === false ? 'No' : 'Unknown'}</dd></dl></details>
  </div>}</QueryState>;
}
