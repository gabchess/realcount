import { Link } from '@tanstack/react-router';
import { Button } from '@/components/ui/button';

export default function QueryState({ query, empty = 'Nothing found', children }) {
  if (query.loading) return <section className="panel" role="status">Reading the graph...</section>;
  if (query.error) return <section className="panel error-panel" role="alert"><h2>The evidence could not load</h2><p>{query.error}</p><Button onClick={query.reload}>Retry</Button></section>;
  if (query.data == null) return <section className="panel"><h1>{empty}</h1><Link className="back-link" to="/groups">Back to groups</Link></section>;
  return children;
}
