import { Workflow } from "lucide-react";
import { Card, FlowDiagram, PageHeader } from "../../components";
import { useAppState } from "../../context/AppState";
import { EDGES, FLOW_HEIGHT, FLOW_WIDTH, GROUPS, LANES, NODES, STEPS } from "./flow";
import { FactContract } from "./FactContract";
import { StatusPrecedence } from "./StatusPrecedence";
import { WhereItRuns } from "./WhereItRuns";

export default function HowItWorks() {
  const { metaSource } = useAppState();
  return (
    <div data-testid="how-it-works" className="space-y-5">
      <PageHeader title="How It Works" icon={<Workflow size={18} />} source={metaSource} eyebrow="Orthova Medical (synthetic) · six ERPs"
        why="One daily snapshot of inventory on hand and nettable inventory — finished goods, raw material and work in process — at customer × item, conformed from six ERP instances on three platforms and served from Lakebase." />
      <Card className="!p-3" testId="flow-card">
        <FlowDiagram nodes={NODES} edges={EDGES} lanes={LANES} groups={GROUPS} width={FLOW_WIDTH} height={FLOW_HEIGHT} />
      </Card>
      <ol className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" aria-label="Steps" data-testid="steps">
        {STEPS.map((s) => (
          <li key={s.n} className="glass rounded-xl p-4" data-testid="step">
            <div className="flex items-center gap-2">
              <span className="grid h-6 min-w-6 place-items-center rounded-full bg-primary px-1.5 font-mono text-ui-2xs font-bold text-primary-foreground">{s.n}</span>
              <span className="text-primary">{s.icon}</span>
              <span className="text-ui-sm font-bold">{s.title}</span>
            </div>
            <p className="mt-1.5 text-ui-xs leading-relaxed text-muted-foreground">{s.text}</p>
          </li>
        ))}
      </ol>
      <FactContract />
      <StatusPrecedence />
      <Card title="Where it runs" subtitle="The workspace objects behind this page, built at request time from the deployment." testId="where-it-runs-card">
        <WhereItRuns />
      </Card>
    </div>
  );
}
