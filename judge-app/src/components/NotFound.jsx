import { Link } from "@tanstack/react-router";
import { Button } from "@/components/ui/button";

export function NotFound({ children }) {
  return (
    <div className="route-fallback">
      <h1>404</h1>
      <p className="text-muted-foreground">{children ?? "The page you are looking for does not exist."}</p>
      <Button asChild><Link to="/">Start over</Link></Button>
    </div>
  );
}
