import { Link } from '@tanstack/react-router';
import { ArrowRight, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useGraph } from '@/graph/GraphProvider';
import { tierLabels, number, percent, utc } from './labels';

export default function Overview() {
  const { overview } = useGraph();
  return <div className="page-stack"><div className="page-heading"><div><h1>Follower overview</h1><p>See shared profile features and interactions with the creator.</p></div><Button asChild><Link to="/groups">Explore groups<ArrowRight aria-hidden="true" /></Link></Button></div>
    <section className="panel overview-panel"><div className="audit-total"><div><span className="count">{number(overview.followers)}</span><span className="count-label">current followers</span></div><p>Audit: <time dateTime={overview.referenceTime}>{utc(overview.referenceTime)}</time></p></div>
      <table className="tier-table"><thead><tr><th>Follower tier</th><th>Followers</th><th>Share</th></tr></thead><tbody>{overview.tiers.map(({ tier, count }) => <tr key={tier}><th scope="row"><span>{tierLabels[tier]}</span><span className="bar-track" aria-hidden="true"><span style={{ width: percent(count, overview.followers) }} /></span></th><td>{number(count)}</td><td>{percent(count, overview.followers)}</td></tr>)}</tbody></table>
      <p className="table-note">Each follower appears in one tier.</p>
    </section>
    <div className="two-column"><section className="panel"><h2>Group coverage</h2><p className="stat-line"><strong>{number(overview.covered)}</strong> followers in {overview.groups.length} groups</p><p><ShieldCheck className="inline-icon" aria-hidden="true" />Includes {overview.groupProtected} protected followers.</p></section>
      <section className="panel"><h2>Unknown activity</h2><p className="stat-line"><strong>{number(overview.unknown)}</strong> followers</p><p>This count overlaps the tiers.</p></section></div>
  </div>;
}
