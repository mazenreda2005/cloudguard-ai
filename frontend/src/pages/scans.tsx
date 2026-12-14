import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { type Fix, type Issue, isPending, type Scan, type ScanDetail, SEVERITIES, useCan, useGet, useSend, useSystem } from "../api";
import { SeverityBar } from "../charts";
import { Badge, Button, Empty, ErrorNotice, JobBadge, Loaded, Notice, Page, Panel, plural, ScanBadge, sentence, SeverityTag, toolName, when } from "../ui";

export const versionName = (kind: "original" | "working") => (kind === "original" ? "Original upload" : "Working copy");

export function ScanTable({ scans, hideProject }: { scans: Scan[]; hideProject?: boolean }) {
  return (
    <table className="table">
      <thead>
        <tr><th>{hideProject ? "Started" : "Project"}</th><th>Version</th><th>Status</th><th className="w-56 max-sm:hidden">Findings</th>{!hideProject && <th className="max-md:hidden">Started</th>}</tr>
      </thead>
      <tbody>
        {scans.map((scan) => (
          <tr key={scan.id}>
            <td><Link className="link" to={`/scans/${scan.id}`}>{hideProject ? when(scan.created_at) : scan.project_name}</Link></td>
            <td className="whitespace-nowrap">{versionName(scan.snapshot_kind)}</td>
            <td><ScanBadge status={scan.status} /></td>
            <td className="max-sm:hidden"><div className="pt-1.5">{["completed", "partial"].includes(scan.status) ? <SeverityBar counts={scan.severity_counts} /> : <span className="text-muted">No result</span>}</div></td>
            {!hideProject && <td className="whitespace-nowrap text-muted max-md:hidden">{when(scan.created_at)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ScansPage() {
  const scans = useGet<Scan[]>("/scans?limit=200", { poll: (d) => d.some((s) => isPending(s.status)) });
  return (
    <Loaded query={scans}>
      {(data) => (
        <Page title="Scan history">
          <Panel flush>{data.length ? <ScanTable scans={data} /> : <Empty title="No scans yet">Upload a project to start the first scan.</Empty>}</Panel>
        </Page>
      )}
    </Loaded>
  );
}

function Findings({ scan }: { scan: ScanDetail }) {
  const [severity, setSeverity] = useState("");
  const [tool, setTool] = useState("");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const navigate = useNavigate();
  const canRequest = useCan("analyst") && scan.is_current;
  const requestFixes = useSend<Fix[], { issue_ids: string[] }>("POST", "/remediations");
  const text = search.trim().toLowerCase();
  const shown = scan.issues.filter(
    (i) => (!severity || i.severity === severity) && (!tool || i.tools.includes(tool)) &&
      (!text || `${i.title} ${i.resource} ${i.file_path}`.toLowerCase().includes(text)),
  );
  const toggle = (issue: Issue) => {
    const next = new Set(selected);
    if (!next.delete(issue.id)) next.add(issue.id);
    setSelected(next);
  };
  const tools = [...new Set(scan.issues.flatMap((i) => i.tools))].sort();
  return (
    <Panel
      title={plural(scan.issues.length, "finding")}
      note="The same problem reported by several tools is listed once."
      flush
      actions={canRequest && (
        <Button
          kind="primary" busy={requestFixes.isPending} disabled={!selected.size}
          onClick={() => requestFixes.mutate({ issue_ids: [...selected] }, { onSuccess: () => navigate("/fixes") })}
        >
          {selected.size ? `Request ${plural(selected.size, "fix", "fixes")}` : "Select findings to fix"}
        </Button>
      )}
    >
      <div className="flex flex-wrap gap-3 px-5 pb-3">
        <label className="text-sm"><span className="mb-1 block text-muted">Severity</span>
          <select className="field" value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="">All severities</option>{SEVERITIES.map((s) => <option key={s} value={s}>{sentence(s)}</option>)}
          </select>
        </label>
        <label className="text-sm"><span className="mb-1 block text-muted">Reported by</span>
          <select className="field" value={tool} onChange={(e) => setTool(e.target.value)}>
            <option value="">All tools</option>{tools.map((t) => <option key={t} value={t}>{toolName(t)}</option>)}
          </select>
        </label>
        <label className="min-w-48 flex-1 text-sm"><span className="mb-1 block text-muted">Search</span>
          <input className="field" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Title, resource or file" />
        </label>
      </div>
      <div className="px-5"><ErrorNotice error={requestFixes.error} title="The fixes were not requested" /></div>
      {shown.length ? (
        <table className="table">
          <thead><tr>{canRequest && <th className="w-8"><span className="sr-only">Select</span></th>}<th>Severity</th><th>Finding</th><th>Reported by</th></tr></thead>
          <tbody>
            {shown.map((issue) => (
              <tr key={issue.id}>
                {canRequest && (
                  <td><input type="checkbox" className="size-5 accent-accent" aria-label={`Select ${issue.title}, ${issue.resource}`} checked={selected.has(issue.id)} disabled={!selected.has(issue.id) && selected.size >= 20} onChange={() => toggle(issue)} /></td>
                )}
                <td><SeverityTag severity={issue.severity} /></td>
                <td className="min-w-64">
                  <Link className="link" to={`/issues/${issue.id}`}>{issue.title}</Link>
                  <p className="mt-0.5 font-mono text-[0.8125rem] text-muted [overflow-wrap:anywhere]">{issue.resource}<br />{issue.file_path}:{issue.start_line}</p>
                </td>
                <td>{issue.tools.map(toolName).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : scan.issues.length ? (
        <Empty title="No findings match these filters" action={<Button onClick={() => { setSeverity(""); setTool(""); setSearch(""); }}>Clear filters</Button>} />
      ) : (
        <Empty title="The scanners reported nothing">That is evidence, not proof: scanners only find what they have rules for.</Empty>
      )}
    </Panel>
  );
}

export function ScanPage() {
  const { id } = useParams();
  const query = useGet<ScanDetail>(`/scans/${id}`, { poll: (d) => isPending(d.status) || isPending(d.ai_review_status) });
  const review = useSend("POST", `/scans/${id}/ai-review`);
  const canRequest = useCan("analyst");
  const mock = useSystem().data?.llm_is_mock;
  return (
    <Loaded query={query}>
      {(scan) => {
        const finished = scan.status === "completed" || scan.status === "partial";
        return (
          <Page
            title={`Scan of ${scan.project_name}`}
            back={[scan.project_name, `/projects/${scan.project_id}`]}
            meta={<><ScanBadge status={scan.status} /><span>{versionName(scan.snapshot_kind)}</span><span>{when(scan.created_at)}</span></>}
            actions={finished && canRequest && scan.is_current && !isPending(scan.ai_review_status) && scan.ai_review_status !== "done" && (
              <Button busy={review.isPending} onClick={() => review.mutate()}>{mock ? "Run mock AI review" : "Run AI review"}</Button>
            )}
          >
            <ErrorNotice error={review.error} />
            {scan.status === "failed" && <Notice tone="bad" title="The scan failed">{scan.error}</Notice>}
            {scan.status === "partial" && <Notice tone="warn" title="Not every scanner finished">Findings may be missing. See the scanner list below, then scan again.</Notice>}
            {finished && !scan.is_current && <Notice title="This is not the latest scan of the current version">Fixes can be requested from the latest scan only.</Notice>}
            {isPending(scan.status) && <Notice tone="accent" title="Scanning">Three scanners read the files. This usually takes under two minutes, and the page updates by itself.</Notice>}
            {isPending(scan.ai_review_status) && <Notice tone="accent" title="AI review is running">It looks for problems the scanners may have missed.</Notice>}
            {scan.ai_review_status === "failed" && <Notice tone="bad" title="The AI review failed">{scan.ai_review_error}</Notice>}
            {finished && <Findings scan={scan} />}
            {scan.tool_runs.length > 0 && (
              <Panel title="Scanners" flush>
                <table className="table">
                  <thead><tr><th>Scanner</th><th>Version</th><th>Result</th><th className="text-right">Raw results</th><th className="text-right">Time</th></tr></thead>
                  <tbody>
                    {scan.tool_runs.map((run) => (
                      <tr key={run.tool}>
                        <td>{toolName(run.tool)}</td><td>{run.version}</td>
                        <td>{run.ok ? <Badge tone="good">Worked</Badge> : <><Badge tone="bad">Failed</Badge><p className="mt-1 text-sm">{run.error}</p></>}</td>
                        <td className="text-right">{run.finding_count}</td><td className="text-right whitespace-nowrap">{(run.duration_ms / 1000).toFixed(1)} s</td>
                      </tr>
                    ))}
                    {scan.ai_review_status && <tr><td>{mock ? "Mock AI review" : "AI review"}</td><td /><td><JobBadge status={scan.ai_review_status} /></td><td /><td /></tr>}
                  </tbody>
                </table>
              </Panel>
            )}
          </Page>
        );
      }}
    </Loaded>
  );
}
