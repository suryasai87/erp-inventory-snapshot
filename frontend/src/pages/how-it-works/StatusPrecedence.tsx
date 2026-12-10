import { Card } from "../../components";
import { useAppState } from "../../context/AppState";
import { STATUS_SOURCE_CODES, statusesOf } from "../../lib/erp";

/** Stock-status precedence (first match wins) from /api/meta, with how each ERP platform produces it. */
export function StatusPrecedence() {
  const { meta } = useAppState();
  const rows = statusesOf(meta);
  return (
    <Card title="Stock status precedence" subtitle="Every atomic quantity slice gets exactly one conformed status — the first match in this order. Source-code mapping is data (ref_source_status_map)." testId="status-precedence">
      <div className="overflow-x-auto rounded-lg border border-border/80">
        <table className="w-full border-collapse text-ui-xs" aria-label="Stock status precedence">
          <thead className="bg-card/90">
            <tr className="text-left text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">
              <th scope="col" className="px-3 py-2">#</th>
              <th scope="col" className="px-3 py-2">Stock status</th>
              <th scope="col" className="px-3 py-2">Fact column</th>
              <th scope="col" className="px-3 py-2">JD Edwards E1</th>
              <th scope="col" className="px-3 py-2">Oracle EBS</th>
              <th scope="col" className="px-3 py-2">SAP S/4HANA</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => {
              const codes = STATUS_SOURCE_CODES[s.stock_status];
              return (
                <tr key={s.stock_status} className="border-t border-border/50" data-testid="status-row">
                  <td className="px-3 py-1.5 font-mono text-muted-foreground">{s.stock_status === "WIP_IN_PROCESS" ? "—" : s.precedence}</td>
                  <td className="px-3 py-1.5"><span className="font-semibold">{s.label}</span> <span className="font-mono text-ui-2xs text-muted-foreground">{s.stock_status}</span></td>
                  <td className="px-3 py-1.5 font-mono">{s.fact_column}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{codes?.jde ?? "—"}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{codes?.oracle ?? "—"}</td>
                  <td className="px-3 py-1.5 font-mono text-muted-foreground">{codes?.sap ?? "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
