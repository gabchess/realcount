import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import AccountDetails from '@/followers/AccountDetails';
export const Route = createFileRoute('/followers/$accountId')({ validateSearch: (search) => ({ group: typeof search.group === 'string' ? search.group : undefined }), head: ({ params }) => ({ meta: [{ title: `${params.accountId} | RealCount` }, { name: 'description', content: 'Inspect profile signals, protection and shared graph features for a fictional follower.' }] }), component: AccountPage });
function AccountPage() { const { accountId } = Route.useParams(); const { group } = Route.useSearch(); return <GraphGate><AccountDetails key={accountId} id={accountId} group={group} /></GraphGate>; }
