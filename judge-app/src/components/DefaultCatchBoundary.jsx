import { ErrorComponent, Link, useRouter } from "@tanstack/react-router";
import { Button } from "@/components/ui/button";

export function DefaultCatchBoundary({ error }) {
  const router = useRouter();

  return (
    <div className="route-fallback">
      <ErrorComponent error={error} />
      <div className="fallback-actions">
        <Button variant="outline" onClick={() => router.invalidate()}>
          Try again
        </Button>
        <Button asChild><Link to="/">Home</Link></Button>
      </div>
    </div>
  );
}
