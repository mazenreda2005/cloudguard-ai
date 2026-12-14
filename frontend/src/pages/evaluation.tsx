import { Link, useNavigate, useParams } from "react-router";
import { type Evaluation, type EvaluationDetail, type EvaluationResults, type Interval, isPending, type Metrics, useCan, useGet, useSend, useSystem } from "../api";
import { BarList, PartsBar } from "../charts";
import { Diff } from "../code";
import { Badge, Button, Empty, ErrorNotice, JobBadge, Loaded, MockBadge, Notice, Page, Panel, percent, plural, sentence, toolName, when } from "../ui";

const STAGES: Record<string, string> = { baseline_scan: "Scanning the benchmark", ai_detection: "AI detection", repair: "Writing fixes", verification: "Scanning the fixed files" };

function StartButtons() {
  const navigate = useNavigate();
  const start = useSend<Evaluation, { include_ai: boolean }>("POST", "/evaluations");
  const system = useSystem().data;
  if (!useCan("analyst")) return null;
  const run = (include_ai: boolean) => start.mutate({ include_ai }, { onSuccess: (e) => navigate(`/evaluation/${e.id}`) });
  const aiLabel = system?.llm_is_mock ? "Run with mock AI" : `Run with AI (${system?.llm_provider ?? "provider"}, uses tokens)`;
  return (
    <div className="flex flex-col items-start gap-2">
      <div className="flex flex-wrap gap-2">
        <Button kind="primary" disabled={start.isPending} onClick={() => run(false)}>Run scanner baseline</Button>
        <Button disabled={start.isPending} onClick={() => run(true)}>{aiLabel}</Button>
      </div>
      <ErrorNotice error={start.error} title="The evaluation did not start" />
    </div>
  );
}

export function EvaluationsPage() {
  const runs = useGet<Evaluation[]>("/evaluations", { poll: (d) => d.some((r) => isPending(r.status)) });
  return (
    <Loaded query={runs}>
      {(data) => (
        <Page title="Evaluation" meta="Measures scanners and AI on labelled test files, where the right answers are known." actions={<StartButtons />}>
          <Panel flush>
            {data.length ? (
              <table className="table">
                <thead><tr><th>Started</th><th>Compared</th><th>Status</th></tr></thead>
                <tbody>{data.map((r) => (
                  <tr key={r.id}><td><Link className="link" to={`/evaluation/${r.id}`}>{when(r.created_at)}</Link></td>
                    <td>{r.include_ai ? <span className="inline-flex flex-wrap items-center gap-2">Scanners and {r.is_mock ? "mock rules" : r.model || r.provider}{r.is_mock && <MockBadge />}</span> : "Scanners only"}</td>
                    <td><JobBadge status={r.status} /></td></tr>
                ))}</tbody>
              </table>
            ) : <Empty title="No evaluation has been run">The scanner baseline scans each test case separately. It takes about 20 minutes and uses no language model.</Empty>}
          </Panel>
        </Page>
      )}
    </Loaded>
  );
}

const ORDER = ["checkov", "kics", "trivy", "scanners", "ai", "scanners_and_ai"];
const label = (name: string, mock: boolean) =>
  ({ scanners: "All scanners", ai: mock ? "Mock AI alone" : "AI alone", scanners_and_ai: mock ? "Scanners + mock AI" : "Scanners + AI" })[name] ?? toolName(name);
const MEASURES = [
  ["Recall", "recall", "recall_ci", "Share of real problems that were found. Higher is better."],
  ["Precision", "precision", "precision_ci", "Share of reported problems that are real. Higher is better."],
  ["F1 score", "f1", null, "Balance of recall and precision. Higher is better."],
  ["False positive rate", "false_positive_rate", "false_positive_rate_ci", "Share of safe settings reported as problems. Lower is better."],
] as const;
const interval = (range: Interval) => (range ? `${percent(range[0])} to ${percent(range[1])}` : "n/a");

function Detection({ results, mock }: { results: EvaluationResults; mock: boolean }) {
  const rows = ORDER.flatMap((name): [string, Metrics][] => (results.detectors[name] ? [[name, results.detectors[name]]] : []));
  return (
    <>
      <Panel title="Detection" note="Thin lines show the 95% confidence interval. Where they overlap, the difference may be chance.">
        <div className="grid gap-x-10 gap-y-7 md:grid-cols-2">
          {MEASURES.map(([title, key, ci, note]) => (
            <div key={key}><h3>{title}</h3><p className="mb-2 text-sm text-muted">{note}</p>
              <BarList caption={title} max={1} format={percent} bars={rows.map(([name, m]) => ({ label: label(name, mock), value: m[key] ?? 0, interval: ci ? m[ci] : null, emphasis: name.startsWith("scanners") }))} /></div>
          ))}
        </div>
      </Panel>
      <Panel title="Detection counts" note="Counted per resource and control that has a label." flush>
        <table className="table">
          <thead><tr><th>Detector</th><th className="text-right">Found</th><th className="text-right">Missed</th><th className="text-right">False alarms</th><th className="text-right">Correctly quiet</th><th>Recall, 95% interval</th><th className="text-right">Not labelled</th></tr></thead>
          <tbody>{rows.map(([name, m]) => <tr key={name}><td className="whitespace-nowrap">{label(name, mock)}</td><td className="text-right">{m.tp}</td><td className="text-right">{m.fn}</td><td className="text-right">{m.fp}</td><td className="text-right">{m.tn}</td><td className="whitespace-nowrap">{interval(m.recall_ci)}</td><td className="text-right">{m.outside_labels}</td></tr>)}</tbody>
        </table>
      </Panel>
    </>
  );
}

const OUTCOMES = [["verified", "Verified", "bg-good"], ["regressed", "Caused a regression", "bg-critical"], ["unresolved", "Not resolved", "bg-[#f2a600]"], ["blocked", "Blocked by safety checks", "bg-[#5f7683]"], ["declined", "No fix offered", "bg-[#93a6b0]"], ["errored", "Request failed", "bg-[#c3ced8]"]] as const;

function Repair({ results, vulnerable, mock }: { results: EvaluationResults; vulnerable: number; mock: boolean }) {
  const r = results.repair;
  if (!r) return null;
  const count = (outcome: string) => r.rows.filter((row) => row.outcome === outcome).length;
  return (
    <>
      <Panel title="From known problem to verified fix" note={`All bars count the same ${vulnerable} labelled problems. Conventional scanning ends at the first bar.`}>
        <BarList caption="Labelled problems remaining at each stage" max={vulnerable} bars={[
          { label: "Found by the original scan", value: results.detectors.scanners?.tp ?? 0 },
          { label: mock ? "Found by mock AI" : "Found by AI alone", value: results.detectors.ai?.tp ?? 0 },
          { label: "Fix applied to a copy", value: r.applied },
          { label: "Verified by a new scan", value: r.verified, emphasis: true },
        ]} />
      </Panel>
      <Panel title="Repair" note={`${plural(r.attempted, "fix", "fixes")} attempted, one at a time. ${r.not_verifiable} more problems were skipped because no scanner sees them, so no scanner could confirm a fix.`}>
        <dl className="mb-5 grid gap-4 sm:grid-cols-2">
          <div><dt className="text-sm text-muted">Verified repair rate</dt><dd className="text-2xl font-semibold tabular-nums">{percent(r.verified_repair_rate)}</dd><dd className="text-sm text-muted">{r.verified} of {r.attempted} attempted, 95% interval {interval(r.verified_repair_rate_ci)}</dd></div>
          <div><dt className="text-sm text-muted">Security regression rate</dt><dd className="text-2xl font-semibold tabular-nums">{percent(r.security_regression_rate)}</dd><dd className="text-sm text-muted">{r.regressed} of {r.applied} applied, 95% interval {interval(r.security_regression_rate_ci)}</dd></div>
        </dl>
        <PartsBar unit="fix attempt" parts={OUTCOMES.map(([key, name, fill]) => ({ label: name, value: count(key), fill }))} />
      </Panel>
      <Panel title="Every fix attempt" flush>
        {r.rows.map((row) => (
          <details key={`${row.case}${row.resource}${row.control}`} className="border-t border-line">
            <summary className="px-5 py-2.5 text-sm hover:bg-ground"><span className="font-mono">{row.case}</span> <span className="mx-2">{row.control}</span><Badge tone={row.outcome === "verified" ? "good" : row.outcome === "regressed" ? "bad" : "warn"}>{sentence(row.outcome)}</Badge></summary>
            {row.detail && <p className="px-5 pb-3 text-sm">{row.detail}</p>}
            {row.diff && <Diff diff={row.diff} />}
          </details>
        ))}
      </Panel>
    </>
  );
}

export function EvaluationPage() {
  const { id } = useParams();
  const query = useGet<EvaluationDetail>(`/evaluations/${id}`, { poll: (d) => isPending(d.status) });
  return (
    <Loaded query={query}>
      {(run) => {
        const names = run.results ? ORDER.filter((n) => run.results?.detectors[n]) : [];
        return (
          <Page title={`Evaluation, ${when(run.created_at)}`} back={["Evaluation", "/evaluation"]}
            meta={<><JobBadge status={run.status} />{run.is_mock && <MockBadge />}{run.dataset.units && <span>{run.dataset.cases} cases, {run.dataset.vulnerable} problems and {run.dataset.units - (run.dataset.vulnerable ?? 0)} safe settings</span>}</>}>
            {run.is_mock && run.include_ai && <Notice tone="warn" title="These AI figures are not AI results">They come from fixed rules that were written with knowledge of these controls. They show that the pipeline works, and say nothing about a language model. Do not report them as findings.</Notice>}
            {run.status === "failed" && <Notice tone="bad" title="The evaluation failed">{run.error}</Notice>}
            {isPending(run.status) && <Notice tone="accent" title={STAGES[run.progress.stage ?? ""] ?? "Waiting to start"}>{(run.progress.total ?? 0) > 1 ? `${run.progress.done} of ${run.progress.total} done. ` : ""}This page updates by itself.</Notice>}
            {run.results && (
              <>
                {run.results.detection_errors.length > 0 && <Notice tone="warn" title={`AI detection failed for ${plural(run.results.detection_errors.length, "case")}`}>These count as missed problems.</Notice>}
                <Detection results={run.results} mock={run.is_mock} />
                <Repair results={run.results} vulnerable={run.dataset.vulnerable ?? 0} mock={run.is_mock} />
                <Panel title="Problems found per control" note="Found, out of the labelled problems for that control." flush>
                  <table className="table">
                    <thead><tr><th>Control</th>{names.map((n) => <th key={n} className="text-right">{label(n, run.is_mock)}</th>)}</tr></thead>
                    <tbody>{run.results.by_control.map((c) => <tr key={c.control}><td className="font-mono text-[0.8125rem]">{c.control}</td>{names.map((n) => { const m = c.detectors[n]; return <td key={n} className="text-right">{m ? `${m.tp} of ${m.tp + m.fn}` : ""}</td>; })}</tr>)}</tbody>
                  </table>
                </Panel>
                <Panel title="How to read this">
                  <ul className="max-w-prose list-disc space-y-1.5 pl-5">
                    <li>The test set is small and was written for this project, so intervals are wide and results may not carry over to other code.</li>
                    <li>Only labelled settings are scored. Findings outside the labels are counted separately and not judged.</li>
                    <li>A fix counts as verified when the scanners stop reporting the problem and report nothing new of medium severity or higher. That is evidence, not proof.</li>
                  </ul>
                  <p className="mt-4 text-sm text-muted [overflow-wrap:anywhere]">Test set {run.dataset.name}, fingerprint {run.dataset.sha256?.slice(0, 16)}. {Object.entries(run.results.tool_versions).map(([t, v]) => `${toolName(t)} ${v}`).join(", ")}.</p>
                </Panel>
              </>
            )}
          </Page>
        );
      }}
    </Loaded>
  );
}
