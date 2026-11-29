import { Button } from '@/components/ui/button';

export default function ActionError({ error, onReload }) {
  return error && <div className="notice error-panel" role="alert"><p>{error}</p><Button variant="outline" onClick={onReload}>Reload review</Button></div>;
}
