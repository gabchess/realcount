import { Link } from '@tanstack/react-router';
import { ArrowRight, Users } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useGraph } from '@/graph/GraphProvider';
import { featureLabels } from './featureLabels';
import { number } from '@/followers/labels';

export default function Groups() {
  const { overview } = useGraph();
  return <div className="page-stack"><div className="page-heading"><h1>Look-alike groups</h1></div>
    {overview.groups.length ? overview.groups.map((group, index) => <section className="panel group-card" key={group.id}><div className="group-icon"><Users aria-hidden="true" /></div><div className="group-summary"><h2>{group.size} members</h2><p>{number(group.pairs)} pairs sharing at least two kinds of profile details</p><div className="feature-list">{group.features.map((feature) => <span key={feature.relation}>{featureLabels[feature.relation]}</span>)}</div></div>
      <Button asChild variant={index ? 'outline' : 'default'}><Link to="/groups/$groupId" params={{ groupId: group.id }}>{index ? 'Open group' : 'Open largest group'}<ArrowRight aria-hidden="true" /></Link></Button></section>) : <section className="panel"><h2>No groups found</h2><Link className="back-link" to="/">Back to overview</Link></section>}
    <p>Shared features describe similarities. They cannot establish who runs an account or whether it broke a rule.</p>
  </div>;
}
