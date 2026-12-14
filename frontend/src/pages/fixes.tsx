import { Check, CircleAlert } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { type ComparedIssue, type Comparison, type Fix, type FixDetail, type FixStatus, isPending, type Scan, SEVERITIES, useCan, useGet, useMe, useSend, useSystem } from "../api";
import { Diff } from "../code";
import { Button, cx, Empty, ErrorNotice, FixBadge, fixLabel, Loaded, MockBadge, modelLine, Notice, Page, Panel, plural, SeverityTag, Sources, toolName, total, when } from "../ui";
import { FixTable } from "./projects";

const FILTERS: FixStatus[] = ["proposed", "approved", "applied", "verified", "unresolved", "regressed", "blocked", "rejected", "failed"];

export function FixesPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const fixes = useGet<Fix[]>("/remediations", { poll: (d) => d.some((f) => isPending(f.status)) });
  return (
    <Loaded query={fixes}>
      {(data) => {
        const shown = status ? data.filter((f) => f.status === status) : data;
        return (
          <Page title="Fixes" meta="Each fix must pass the safety checks, then a person's review, then a new scan.">
            <label className="block w-64 text-sm">
              <span className="mb-1 block text-muted">Status</span>
              <select className="field" value={status} onChange={(e) => setParams(e.target.value ? { status: e.target.value } : {})}>
                <option value="">All ({data.length})</option>
                {FILTERS.map((s) => <option key={s} value={s}>{fixLabel(s)} ({data.filter((f) => f.status === s).length})</option>)}
              </select>
            </label>
            <Panel flush>
              {shown.length ? <FixTable fixes={shown} />
                : data.length ? <Empty title="No fixes have this status" action={<Button onClick={() => setParams({})}>Show all fixes</Button>} />
                : <Empty title="No fixes yet">Open a scan, select findings, and request fixes for them.</Empty>}
            </Panel>
          </Page>
        );
      }}
    </Loaded>
  );
}

// --- one fix -----------------------------------------------------------------

const REACHED: Record<FixStatus, number> = {
  generating: 0, failed: 0, blocked: 1, proposed: 2, rejected: 2, approved: 3, applied: 4, verified: 5, unresolved: 4, regressed: 4,
};
const STOPPED: FixStatus[] = ["failed", "blocked", "rejected", "unresolved", "regressed"];
const RESCAN_NOTE: Partial<Record<FixStatus, string>> = {
  verified: "confirmed by the scanners", regressed: "new problem found", unresolved: "finding is not confirmed gone",
};

/** The path every fix follows, and where this one is. */
function Track({ fix }: { fix: FixDetail }) {
  const at = REACHED[fix.status];
  const stopped = STOPPED.includes(fix.status);
  const applied = fix.applied_snapshot_id !== null;
  const steps = [
    ["Written", fix.is_mock ? "by mock rules" : "by the model"],
    ["Safety checks", fix.status === "blocked" ? "stopped here" : at > 1 ? "passed" : "run automatically"],
    ["Review", fix.reviewed_by ? `${fix.status === "rejected" ? "rejected" : "approved"} by ${fix.reviewed_by}` : "a person decides"],
    ["Applied", applied ? "to a working copy" : "to a working copy, never deployed"],
    ["Scanned again", RESCAN_NOTE[fix.status] ?? "confirms the result"],
  ] as const;
  return (
    <ol className="grid gap-y-3 rounded-lg border border-line bg-surface px-5 py-4 sm:grid-cols-5 sm:gap-x-2">
      {steps.map(([name, note], i) => {
        const failedHere = stopped && i === at;
        const done = i < at;
        const current = i === at && !failedHere;
        const circle = failedHere ? "border-bad bg-bad text-white" : done ? "border-good bg-good text-white" : current ? "border-accent" : "border-[#b9c6cd]";
        return (
          <li key={name} aria-current={i === at ? "step" : undefined} className="flex gap-3 sm:block">
            <span aria-hidden className="flex items-center sm:mb-2">
              <span className={cx("grid size-6 shrink-0 place-items-center rounded-full border-2", circle)}>
                {failedHere ? <CircleAlert size={14} /> : done ? <Check size={14} strokeWidth={3} /> : current && <span className="size-2 rounded-full bg-accent" />}
              </span>
              {i < steps.length - 1 && <span className={cx("ml-2 hidden h-0.5 flex-1 sm:block", done ? "bg-good" : "bg-line")} />}
            </span>
            <span className="min-w-0">
              <span className={cx("block font-medium", i > at && "text-muted")}>{name}</span>
              <span className="block text-sm text-muted [overflow-wrap:anywhere]">{note}</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function Review({ fix }: { fix: FixDetail }) {
  const [note, setNote] = useState("");
  const body = { diff_sha256: fix.diff_sha256 ?? "", note };
  const approve = useSend<FixDetail, typeof body>("POST", `/remediations/${fix.id}/approve`);
  const reject = useSend<FixDetail, typeof body>("POST", `/remediations/${fix.id}/reject`);
  const canReview = useCan("reviewer");
  const me = useMe().data;
  const needsSomeoneElse = useSystem().data?.require_four_eyes && me?.email === fix.requested_by;
  if (!canReview) return <Notice title="Waiting for a reviewer">Someone with the reviewer role can approve or reject this fix.</Notice>;
  return (
    <Panel title="Your decision" note={needsSomeoneElse ? "You requested this fix, so a different reviewer must approve it." : "Approval covers exactly the changes shown above. If they differ later, the fix cannot be applied."}>
      <label className="block max-w-2xl">
        <span className="mb-1 block font-medium">Note (optional)</span>
        <textarea className="field" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="my-3 max-w-2xl"><ErrorNotice error={approve.error ?? reject.error} title="Your decision was not saved" /></div>
      <div className="flex flex-wrap gap-2">
        {!needsSomeoneElse && <Button kind="primary" busy={approve.isPending} disabled={reject.isPending} onClick={() => approve.mutate(body)}>Approve fix</Button>}
        <Button kind="danger" busy={reject.isPending} disabled={approve.isPending} onClick={() => reject.mutate(body)}>Reject fix</Button>
      </div>
    </Panel>
  );
}

function Apply({ fix }: { fix: FixDetail }) {
  const navigate = useNavigate();
  const apply = useSend<Scan, { remediation_ids: string[] }>("POST", `/projects/${fix.project_id}/apply`);
  const canApply = useCan("reviewer");
  if (!canApply) return null;
  return (
    <Panel title="Apply this fix" note="It goes into a separate working copy, which is then scanned again. Nothing is deployed.">
      <div className="mb-3"><ErrorNotice error={apply.error} title="The fix was not applied" /></div>
      <div className="flex flex-wrap items-center gap-4">
        <Button kind="primary" busy={apply.isPending} onClick={() => apply.mutate({ remediation_ids: [fix.id] }, { onSuccess: (scan) => navigate(`/scans/${scan.id}`) })}>
          Apply fix and scan again
        </Button>
        <Link className="link" to={`/projects/${fix.project_id}`}>Apply several fixes together</Link>
      </div>
    </Panel>
  );
}

function Verification({ fix }: { fix: FixDetail }) {
  const v = fix.verification;
  if (!v) return null;
  return (
    <div className="space-y-3">
      {v.regressions.length > 0 && (
        <Notice tone="bad" title={`This fix introduced ${plural(v.regressions.length, "new finding")}`}>
          <ul className="list-disc pl-5">{v.regressions.map((r) => <li key={r.title + r.resource}>{r.title} ({r.severity}), <code>{r.resource}</code></li>)}</ul>
          <p className="mt-1">Go back one version on the project page, or request another fix.</p>
        </Notice>
      )}
      {fix.status === "verified" && (
        <Notice tone="good" title={fix.issues.length > 1 ? "The findings are gone after a new scan" : "The finding is gone after a new scan"}>
          {new Intl.ListFormat("en").format(v.tools.map(toolName))} scanned the result. That is strong evidence, but not proof that the configuration is safe.
        </Notice>
      )}
      {v.not_fixed.length > 0 && <Notice tone="warn" title="Still reported after the fix">{v.not_fixed.join(", ")}</Notice>}
      {v.unverified.length > 0 && <Notice tone="warn" title="Could not be confirmed">No working scanner covers: {v.unverified.join(", ")}. Check it by hand.</Notice>}
      {fix.applied_snapshot_id && <p><Link className="link" to={`/comparisons/${fix.applied_snapshot_id}`}>Compare before and after</Link></p>}
    </div>
  );
}

export function FixPage() {
  const { id } = useParams();
  const query = useGet<FixDetail>(`/remediations/${id}`, { poll: (d) => isPending(d.status) });
  return (
    <Loaded query={query}>
      {(fix) => (
        <Page
          title={fix.issues.map((i) => i.title).join(", ")}
          back={[fix.project_name, `/projects/${fix.project_id}`]}
          meta={<><FixBadge status={fix.status} />{fix.is_mock && <MockBadge />}<span>Requested by {fix.requested_by}, {when(fix.created_at)}</span></>}
        >
          <Track fix={fix} />
          <Verification fix={fix} />
          {fix.status === "generating" && <Notice tone="accent" title="The fix is being written">This page updates by itself.</Notice>}
          {fix.status === "failed" && <Notice tone="bad" title="No fix was produced">{fix.error}</Notice>}
          {fix.status === "blocked" && (
            <Notice tone="warn" title="The safety checks stopped this fix"><ul className="list-disc pl-5">{fix.guardrail_errors.map((e) => <li key={e}>{e}</li>)}</ul></Notice>
          )}
          {fix.diff && <Panel title="Proposed changes" note={fix.summary} flush><Diff diff={fix.diff} /></Panel>}
          {fix.rationale && (
            <Panel title="Reasoning">
              <dl className="max-w-prose space-y-3">
                <div><dt className="font-semibold">Why this resolves it</dt><dd>{fix.rationale}</dd></div>
                {fix.side_effects && <div><dt className="font-semibold">Check before you deploy</dt><dd>{fix.side_effects}</dd></div>}
              </dl>
              <div className="mt-4 space-y-3"><Sources sources={fix.sources} /><p className="text-sm text-muted">{modelLine(fix)}</p></div>
            </Panel>
          )}
          {fix.status === "proposed" && <Review fix={fix} />}
          {fix.status === "approved" && <Apply fix={fix} />}
          {fix.reviewed_at && (
            <Panel title="Review">
              <p>{fix.status === "rejected" ? "Rejected" : "Approved"} by {fix.reviewed_by}, {when(fix.reviewed_at)}.</p>
              {fix.review_note && <p className="mt-1 max-w-prose">{fix.review_note}</p>}
            </Panel>
          )}
          <Panel title="Findings this fix covers" flush>
            <table className="table">
              <thead><tr><th>Severity</th><th>Finding</th></tr></thead>
              <tbody>
                {fix.issues.map((i) => (
                  <tr key={i.id}>
                    <td className="w-28"><SeverityTag severity={i.severity} /></td>
                    <td><Link className="link" to={`/issues/${i.id}`}>{i.title}</Link><p className="font-mono text-[0.8125rem] text-muted [overflow-wrap:anywhere]">{i.resource}</p></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
        </Page>
      )}
    </Loaded>
  );
}

// --- before and after --------------------------------------------------------

function IssueList({ title, note, issues }: { title: string; note?: string; issues: ComparedIssue[] }) {
  if (!issues.length) return null;
  return (
    <Panel title={`${title} (${issues.length})`} note={note} flush>
      <table className="table">
        <thead><tr><th>Severity</th><th>Finding</th><th className="max-sm:hidden">Reported by</th></tr></thead>
        <tbody>
          {issues.map((i) => (
            <tr key={i.issue_id || i.title + i.resource}>
              <td className="w-28"><SeverityTag severity={i.severity} /></td>
              <td>
                {i.issue_id ? <Link className="link" to={`/issues/${i.issue_id}`}>{i.title}</Link> : i.title}
                <p className="font-mono text-[0.8125rem] text-muted [overflow-wrap:anywhere]">{i.resource}<br />{i.file_path}</p>
              </td>
              <td className="max-sm:hidden">{i.tools.map(toolName).join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

const signed = (n: number) => (n > 0 ? `+${n}` : String(n));

export function ComparisonPage() {
  const { id } = useParams();
  const query = useGet<Comparison>(`/snapshots/${id}/comparison`);
  return (
    <Loaded query={query}>
      {(c) => (
        <Page
          title={`Before and after: ${c.project_name}`}
          back={[c.project_name, `/projects/${c.project_id}`]}
          meta={<span>{c.fixed.length} fixed, {c.unresolved.length} unresolved, {plural(c.regressions.length, "regression")}. <Link className="link" to={`/scans/${c.baseline_scan_id}`}>Scan before</Link>, <Link className="link" to={`/scans/${c.scan_id}`}>scan after</Link></span>}
        >
          {c.regressions.length > 0
            ? <Notice tone="bad" title={`${plural(c.regressions.length, "new finding")} of medium severity or higher`}>The changes introduced problems that were not there before. Review them below before using this version.</Notice>
            : <Notice tone="good" title="No new findings of medium severity or higher" />}
          {c.unverified.length > 0 && <Notice tone="warn" title="Some results could not be compared">A scanner worked in only one of the two scans, so {plural(c.unverified.length, "finding")} cannot be confirmed as fixed or new.</Notice>}
          <Panel title="Scanner findings" flush>
            <table className="table">
              <thead><tr><th>Severity</th><th className="text-right">Before</th><th className="text-right">After</th><th className="text-right">Change</th></tr></thead>
              <tbody>
                {SEVERITIES.map((s) => (
                  <tr key={s}><td><SeverityTag severity={s} /></td><td className="text-right">{c.before[s]}</td><td className="text-right">{c.after[s]}</td><td className="text-right">{signed(c.after[s] - c.before[s])}</td></tr>
                ))}
                <tr className="font-semibold"><td>Total</td><td className="text-right">{total(c.before)}</td><td className="text-right">{total(c.after)}</td><td className="text-right">{signed(total(c.after) - total(c.before))}</td></tr>
              </tbody>
            </table>
          </Panel>
          <IssueList title="Regressions" note="New findings of medium severity or higher." issues={c.regressions} />
          <IssueList title="Fixed" note="Reported before, and gone after the new scan." issues={c.fixed} />
          <IssueList title="Unresolved" note="Reported in both scans." issues={c.unresolved} />
          <IssueList title="New low-severity findings" note="Usually missing tags or descriptions. They do not count as regressions." issues={c.minor} />
          <IssueList title="Not comparable" issues={c.unverified} />
          <Panel title="Changes" flush><Diff diff={c.diff} /></Panel>
        </Page>
      )}
    </Loaded>
  );
}
