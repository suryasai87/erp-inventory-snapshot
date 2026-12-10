import { Lock, UserCog } from "lucide-react";
import { useState } from "react";
import { EmptyState, PageHeader, SkeletonCard, StorePill } from "../../components";
import { useAppState } from "../../context/AppState";
import { AuditCard, RunsCard } from "./Activity";
import { AdminsCard } from "./AdminsCard";

export default function Admin() {
  const { me, meLoaded } = useAppState();
  const [tick, setTick] = useState(0);
  return (
    <div data-testid="admin-page" className="space-y-4">
      <PageHeader title="Admin" icon={<UserCog size={18} />} pill={me?.is_admin ? <StorePill available label="Lakebase · erpinv_app" detail="Admins and the audit trail live in the app's governed Lakebase schema." /> : null}
        why="Who can approve nettable-rule changes, the daily snapshot job's recent runs, and the audit trail of every governed action." />
      {!meLoaded ? <SkeletonCard lines={6} />
        : !me?.is_admin ? (
          <EmptyState icon={<Lock size={24} />} title="Admins only"
            message={me ? `${me.email} is not an app admin. Ask an admin to grant you access (with a reason) from this page.` : "Your identity could not be read, so admin features are hidden."} />
        ) : (
          <>
            <AdminsCard onChanged={() => setTick((t) => t + 1)} />
            <div className="grid gap-4 2xl:grid-cols-2">
              <RunsCard />
              <AuditCard tick={tick} />
            </div>
          </>
        )}
    </div>
  );
}
