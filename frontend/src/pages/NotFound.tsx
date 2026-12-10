import { Compass } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";

export default function NotFound() {
  const { pathname } = useLocation();
  return (
    <div data-testid="not-found" className="py-10">
      <EmptyState icon={<Compass size={26} />} title="This page does not exist"
        message={<>Nothing lives at <code className="font-mono">{pathname}</code>. Every page is in the sidebar.</>}
        action={<Link to="/" className="mt-2 rounded-lg bg-primary px-3 py-1.5 text-ui-sm font-semibold text-primary-foreground">Go to How It Works</Link>} />
    </div>
  );
}
