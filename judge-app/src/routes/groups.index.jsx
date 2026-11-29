import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import Groups from '@/groups/Groups';
export const Route = createFileRoute('/groups/')({ head: () => ({ meta: [{ title: 'Groups | RealCount' }, { name: 'description', content: 'Inspect followers linked by shared profile features.' }] }), component: () => <GraphGate><Groups /></GraphGate> });
