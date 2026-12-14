import { Link, useNavigate, useParams } from "react-router";
import { type Analysis, type Fix, type IssueDetail, isPending, useCan, useGet, useSend } from "../api";
import { CodeExcerpt } from "../code";
import { Badge, Button, Empty, ErrorNotice, FixBadge, Loaded, MockBadge, modelLine, Notice, Page, Panel, sentence, SeverityTag, Sources, toolName } from "../ui";

const ASSESSMENT = {
  confirmed: ["Confirmed problem", "bad"],
  likely_false_positive: ["Probably a false alarm", "neutral"],
  needs_context: ["Needs more context", "warn"],
} as const;

function Explanation({ analysis }: { analysis: Analysis }) {
  if (isPending(analysis.status)) return <Notice tone="accent" title="Writing an explanation">This page updates by itself.</Notice>;
  if (analysis.status === "failed" || !analysis.result) return <Notice tone="bad" title="No explanation was produced">{analysis.error}</Notice>;
  const r = analysis.result;
  const [label, tone] = ASSESSMENT[r.assessment];
  const parts = [
    ["What is wrong", r.explanation],
    ["How it could be abused", r.attack_scenario],
    ["What could be lost", r.impact],
    ["What to change", r.recommendation],
    ["Why this assessment", r.assessment_reason],
  ] as const;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {analysis.is_mock && <MockBadge />}
        <Badge tone={tone}>{label}</Badge>
        <Badge>{sentence(r.exploitability)} exploitability</Badge>
      </div>
      <dl className="max-w-prose space-y-3">
        {parts.map(([term, text]) => <div key={term}><dt className="font-semibold">{term}</dt><dd>{text}</dd></div>)}
      </dl>
      <Sources sources={analysis.sources} />
      <p className="text-sm text-muted">{modelLine(analysis)}</p>
    </div>
  );
}

const CLOSED = ["failed", "blocked", "rejected", "unresolved", "regressed", "verified"];

export function IssuePage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const query = useGet<IssueDetail>(`/issues/${id}`, {
    poll: (d) => d.analyses.some((a) => isPending(a.status)) || d.remediations.some((r) => r.status === "generating"),
  });
  const analyze = useSend("POST", `/issues/${id}/analyze`);
  const fix = useSend<Fix[], { issue_ids: string[] }>("POST", "/remediations");
  const canAsk = useCan("analyst");
  return (
    <Loaded query={query}>
      {(issue) => {
        const latest = issue.analyses[0];
        const open = issue.remediations.find((r) => !CLOSED.includes(r.status));
        const askForFix = () =>
          fix.mutate({ issue_ids: [issue.id] }, { onSuccess: ([created]) => created && navigate(`/fixes/${created.id}`) });
        return (
          <Page
            title={issue.title}
            back={[`Scan of ${issue.project_name}`, `/scans/${issue.scan_id}`]}
            meta={<><SeverityTag severity={issue.severity} /><span>{sentence(issue.category)}</span><span className="font-mono [overflow-wrap:anywhere]">{issue.resource}</span></>}
            actions={canAsk && issue.is_current && (open
              ? <Button kind="primary" onClick={() => navigate(`/fixes/${open.id}`)}>View the fix</Button>
              : <Button kind="primary" busy={fix.isPending} onClick={askForFix}>Request a fix</Button>)}
          >
            <ErrorNotice error={fix.error} title="The fix was not requested" />
            {!issue.is_current && <Notice title="This finding is from an earlier scan">Open the latest scan of the current version to request a fix.</Notice>}
            <Panel title="Code" note={`${issue.file_path}, line ${issue.start_line}${issue.end_line > issue.start_line ? ` to ${issue.end_line}` : ""}`} flush>
              <CodeExcerpt lines={issue.code.lines} start={issue.code.start_line} from={issue.start_line} to={issue.end_line} label={`Code from ${issue.file_path}`} />
            </Panel>
            <Panel title="Explanation" actions={canAsk && latest && !isPending(latest.status) && <Button busy={analyze.isPending} onClick={() => analyze.mutate()}>Explain again</Button>}>
              <div className="space-y-3">
                <ErrorNotice error={analyze.error} />
                {latest ? <Explanation analysis={latest} /> : (
                  <>
                    <p className="max-w-prose text-muted">Get a plain-language explanation of this finding, with links to the documentation it is based on.</p>
                    {canAsk && <Button busy={analyze.isPending} onClick={() => analyze.mutate()}>Explain this finding</Button>}
                  </>
                )}
              </div>
            </Panel>
            <Panel title="Evidence" note="The original result from each tool." flush>
              <table className="table">
                <thead><tr><th>Tool</th><th>Rule</th><th>Result</th></tr></thead>
                <tbody>
                  {issue.findings.map((f) => (
                    <tr key={`${f.tool}${f.rule_id}${f.start_line}`}>
                      <td className="whitespace-nowrap">{toolName(f.tool)}{f.is_mock && <div className="mt-1"><MockBadge /></div>}</td>
                      <td className="font-mono text-[0.8125rem] [overflow-wrap:anywhere]">
                        {f.guideline_url ? <a className="link" href={f.guideline_url} target="_blank" rel="noreferrer noopener">{f.rule_id}</a> : f.rule_id}
                      </td>
                      <td className="min-w-56"><p>{f.title}</p>{f.description && f.description !== f.title && <p className="max-w-prose text-muted">{f.description}</p>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
            <Panel title="Fixes" flush>
              {issue.remediations.length ? (
                <ul className="px-5 pb-4">
                  {issue.remediations.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                      <Link className="link" to={`/fixes/${r.id}`}>{r.summary || "Fix"}</Link><FixBadge status={r.status} />
                    </li>
                  ))}
                </ul>
              ) : <Empty title="No fix requested yet" />}
            </Panel>
          </Page>
        );
      }}
    </Loaded>
  );
}
