import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import Overview from '@/followers/Overview';

export const Route = createFileRoute('/')({
  head: () => ({ meta: [{ title: 'Follower overview | RealCount' }, { name: 'description', content: 'Explore shared profile features and post interactions in a fictional follower graph.' }] }),
  component: () => <GraphGate><Overview /></GraphGate>,
});
