import { Link } from "react-router";
import { type Fix, type Overview, useCan, useGet } from "../api";
import { BarList, SeverityBar, SeverityLegend } from "../charts";
import { ButtonLink, Empty, FixBadge, Loaded, Page, Panel, plural, sentence, toolName, total } from "../ui";
import { ScanTable } from "./scans";

const OUTCOMES = ["proposed", "approved", "applied", "verified", "unresolved", "regressed", "blocked", "rejected", "failed"] as const;

export function OverviewPage() {
  const overview = useGet<Overview>("/overview", { poll: (d) => d.recent_scans.some((s) => s.status === "queued" || s.status === "running") });
  const proposed = useGet<Fix[]>("/remediations?status=proposed");
  const canUpload = useCan("analyst");
  return (
    <Loaded query={overview}>
      {(data) => {
        const open = total(data.open_issues);
        const urgent = data.open_issues.critical + data.open_issues.high;
        const riskMax = Math.max(...data.projects_at_risk.map((p) => total(p.severity_counts)), 1);
        if (!data.projects) {
          return (
            <Page title="Overview">
              <Panel>
                <Empty title="No projects yet" action={canUpload && <ButtonLink kind="primary" to="/projects/new">Upload a project</ButtonLink>}>
                  Upload Terraform or Kubernetes files. Checkov, KICS and Trivy scan them, and the results appear here.
                </Empty>
              </Panel>
            </Page>
          );
        }
        return (
          <Page
            title={urgent ? `${plural(urgent, "critical or high finding")} open across ${plural(data.projects, "project")}` : `No critical or high findings across ${plural(data.projects, "project")}`}
            meta={<SeverityLegend counts={data.open_issues} />}
            actions={canUpload && <ButtonLink kind="primary" to="/projects/new">Upload a project</ButtonLink>}
          >
            <div className="grid gap-6 lg:grid-cols-[1.5fr_1fr]">
              <Panel title="Projects at risk" note="Open findings in each project's current version, worst first." flush>
                {data.projects_at_risk.length ? (
                  <ul className="px-5 pb-4">
                    {data.projects_at_risk.map((p) => (
                      <li key={p.project_id} className="grid grid-cols-[minmax(0,1fr)_2.5rem] items-center gap-x-3 gap-y-1 py-2 sm:grid-cols-[minmax(0,11rem)_1fr_2.5rem]">
                        <Link className="link truncate" to={`/projects/${p.project_id}`}>{p.name}</Link>
                        <span className="order-3 col-span-2 sm:order-none sm:col-span-1"><SeverityBar counts={p.severity_counts} max={riskMax} /></span>
                        <span className="text-right font-semibold tabular-nums">{total(p.severity_counts)}</span>
                      </li>
                    ))}
                  </ul>
                ) : <Empty title="No open findings" />}
              </Panel>
              <Panel title="Waiting for a decision" note="Fixes that a reviewer needs to approve or reject." flush>
                {proposed.data?.length ? (
                  <ul className="px-5 pb-4">
                    {proposed.data.slice(0, 6).map((fix) => (
                      <li key={fix.id} className="border-b border-line/70 py-2.5 last:border-0">
                        <Link className="link" to={`/fixes/${fix.id}`}>{fix.issues.map((i) => i.title).join(", ")}</Link>
                        <p className="text-sm text-muted">{fix.project_name}</p>
                      </li>
                    ))}
                  </ul>
                ) : <Empty title="Nothing to review">Request a fix from a finding, and it appears here once it passes the safety checks.</Empty>}
              </Panel>
            </div>
            <div className="grid gap-6 lg:grid-cols-3">
              <Panel title="Findings by category">
                <BarList caption="Findings by category" bars={data.by_category.map((c) => ({ label: sentence(c.category), value: c.count }))} />
              </Panel>
              <Panel title="Reported by" note={`${plural(open, "finding")}. Tools overlap, so these add up to more.`}>
                <BarList caption="Findings by tool" bars={data.by_tool.map((t) => ({ label: toolName(t.tool), value: t.count }))} />
              </Panel>
              <Panel title="Fixes so far">
                <dl className="space-y-1.5">
                  {OUTCOMES.filter((s) => data.remediations[s]).map((status) => (
                    <div key={status} className="flex items-center justify-between">
                      <dt><FixBadge status={status} /></dt>
                      <dd className="font-semibold tabular-nums">{data.remediations[status]}</dd>
                    </div>
                  ))}
                </dl>
                {!OUTCOMES.some((s) => data.remediations[s]) && <p className="text-sm text-muted">No fixes have been requested.</p>}
              </Panel>
            </div>
            <Panel title="Recent scans" flush actions={<Link className="link text-sm" to="/scans">All scans</Link>}>
              <ScanTable scans={data.recent_scans} />
            </Panel>
          </Page>
        );
      }}
    </Loaded>
  );
}
