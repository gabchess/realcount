import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import Review from '@/review/Review';
export const Route = createFileRoute('/review')({ validateSearch: (search) => ({ account: typeof search.account === 'string' ? search.account : undefined }), head: () => ({ meta: [{ title: 'Review for practice | RealCount' }, { name: 'description', content: 'Approve fictional followers individually and practice a removal with zero real removals.' }] }), component: ReviewPage });
function ReviewPage() { const { account } = Route.useSearch(); return <GraphGate><Review key={account || 'all'} accountId={account} /></GraphGate>; }
