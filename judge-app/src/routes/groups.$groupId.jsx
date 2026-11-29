import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import GroupDetails from '@/groups/GroupDetails';
export const Route = createFileRoute('/groups/$groupId')({ head: () => ({ meta: [{ title: 'Group evidence | RealCount' }, { name: 'description', content: 'Read shared feature paths and inspect members of a fictional follower group.' }] }), component: GroupPage });
function GroupPage() { const { groupId } = Route.useParams(); return <GraphGate><GroupDetails id={groupId} /></GraphGate>; }
