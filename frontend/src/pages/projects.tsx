import { FileUp, FolderUp } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { API, type Fix, isPending, type Project, type ProjectDetail, type Scan, type SourceFile, useCan, useGet, useSend } from "../api";
import { SeverityBar, SeverityLegend } from "../charts";
import { Button, ButtonLink, cx, Dialog, DownloadLink, Empty, ErrorNotice, Field, FixBadge, Loaded, Page, Panel, plural, ScanBadge, when } from "../ui";
import { ScanTable, versionName } from "./scans";

const fixTitle = (fix: Fix) => fix.issues.map((i) => i.title).join(", ");

export function ProjectsPage() {
  const projects = useGet<Project[]>("/projects", { poll: (d) => d.some((p) => isPending(p.latest_scan?.status)) });
  const canUpload = useCan("analyst");
  const upload = canUpload && <ButtonLink kind="primary" to="/projects/new">Upload a project</ButtonLink>;
  return (
    <Loaded query={projects}>
      {(data) => (
        <Page title="Projects" actions={upload}>
          <Panel flush>
            {data.length ? (
              <table className="table">
                <thead><tr><th>Project</th><th>Latest scan</th><th className="w-64 max-sm:hidden">Open findings</th><th className="max-md:hidden">Added</th></tr></thead>
                <tbody>
                  {data.map((p) => (
                    <tr key={p.id}>
                      <td><Link className="link" to={`/projects/${p.id}`}>{p.name}</Link>{p.description && <p className="max-w-md text-muted">{p.description}</p>}</td>
                      <td>{p.latest_scan ? <ScanBadge status={p.latest_scan.status} /> : "Not scanned"}</td>
                      <td className="max-sm:hidden"><div className="pt-1.5">{p.latest_scan && !isPending(p.latest_scan.status) && p.latest_scan.status !== "failed" && <SeverityBar counts={p.latest_scan.severity_counts} />}</div></td>
                      <td className="whitespace-nowrap text-muted max-md:hidden">{when(p.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <Empty title="No projects yet" action={upload}>A project is a set of Terraform or Kubernetes files that belong together.</Empty>}
          </Panel>
        </Page>
      )}
    </Loaded>
  );
}

// --- upload ------------------------------------------------------------------

const ACCEPTED = [".tf", ".tfvars", ".yaml", ".yml", ".zip"];
const SKIPPED_FOLDERS = /(^|\/)(\.terraform|\.git|node_modules|__MACOSX)\//;
const pathOf = (file: File) => file.webkitRelativePath || file.name;
const PICKER =
  "inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-md border border-[#a9b8c0] bg-surface px-4 font-medium hover:bg-[#eaf0f3] has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent";

export function NewProjectPage() {
  const navigate = useNavigate();
  const create = useSend<{ project_id: string; scan_id: string }, FormData>("POST", "/projects");
  const [files, setFiles] = useState<File[]>([]);
  const [ignored, setIgnored] = useState(0);
  const [name, setName] = useState("");
  const [problems, setProblems] = useState<{ name?: string; files?: string }>({});
  const [dragging, setDragging] = useState(false);

  const choose = (list: FileList | null) => {
    if (!list?.length) return;
    const all = [...list];
    const usable = all.filter((f) => ACCEPTED.some((s) => f.name.toLowerCase().endsWith(s)) && !SKIPPED_FOLDERS.test(pathOf(f)));
    setFiles(usable);
    setIgnored(all.length - usable.length);
    setProblems((p) => ({ ...p, files: usable.length ? undefined : "None of these files can be scanned. Choose .tf, .tfvars, .yaml, .yml or .zip files." }));
    const folder = usable[0]?.webkitRelativePath?.split("/")[0];
    if (!name && folder) setName(folder);
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = {
      name: name.trim() ? undefined : "Enter a name for the project.",
      files: files.length ? undefined : "Choose the files to scan.",
    };
    setProblems(found);
    if (found.name || found.files) return;
    const form = new FormData();
    form.set("name", name.trim());
    form.set("description", String(new FormData(event.currentTarget).get("description") ?? ""));
    // The path travels as the file name, so folders survive the upload.
    for (const file of files) form.append("files", file, pathOf(file));
    create.mutate(form, { onSuccess: (result) => navigate(`/scans/${result.scan_id}`) });
  };

  return (
    <Page title="Upload a project" back={["Projects", "/projects"]}>
      <Panel className="max-w-2xl">
        <form onSubmit={submit} noValidate className="space-y-4">
          <Field
            label="Project name" name="name" value={name} maxLength={120} error={problems.name}
            onChange={(e) => { setName(e.target.value); setProblems((p) => ({ ...p, name: undefined })); }}
          />
          <Field label="Description (optional)" name="description" maxLength={2000} />
          {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the buttons inside do the same as dropping */}
          <fieldset
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); choose(e.dataTransfer.files); }}
          >
            <legend className="mb-1 font-medium">Files</legend>
            <div className={cx("rounded-lg border-2 border-dashed p-5", dragging ? "border-accent bg-accent-wash" : problems.files ? "border-bad" : "border-[#a9b8c0]")}>
              <div className="flex flex-wrap items-center gap-3">
                <label className={PICKER}>
                  <FileUp aria-hidden size={16} />Choose files
                  <input type="file" multiple accept={ACCEPTED.join(",")} className="sr-only" onChange={(e) => choose(e.target.files)} />
                </label>
                <label className={PICKER}>
                  <FolderUp aria-hidden size={16} />Choose a folder
                  <input type="file" multiple {...{ webkitdirectory: "" }} className="sr-only" onChange={(e) => choose(e.target.files)} />
                </label>
                <span className="text-sm text-muted">or drop files here</span>
              </div>
              <p className={cx("mt-3 text-sm", problems.files ? "text-bad" : "text-muted")}>
                {problems.files ?? "Terraform, Kubernetes YAML or a zip. Up to 200 files, 512 KB each and 5 MB in total."}
              </p>
              {files.length > 0 && (
                <div className="mt-3 text-sm">
                  <p className="font-medium">
                    {plural(files.length, "file")} ready{ignored > 0 && `, ${ignored} skipped because they cannot be scanned`}
                  </p>
                  <ul className="mt-1 max-h-40 overflow-auto font-mono text-[0.8125rem] text-muted">
                    {files.map((f) => <li key={pathOf(f)}>{pathOf(f)}</li>)}
                  </ul>
                </div>
              )}
            </div>
          </fieldset>
          <p className="text-sm text-muted">Files are read, never run. Passwords and keys found in them are hidden before anything reaches a language model.</p>
          <ErrorNotice error={create.error} title="The project was not uploaded" />
          <Button type="submit" kind="primary" busy={create.isPending}>Upload and scan</Button>
        </form>
      </Panel>
    </Page>
  );
}

// --- one project -------------------------------------------------------------

function Files({ snapshotId }: { snapshotId: string }) {
  const files = useGet<SourceFile[]>(`/snapshots/${snapshotId}/files`);
  return (
    <Panel title="Files in the current version" flush actions={<DownloadLink href={`${API}/snapshots/${snapshotId}/archive`}>Download zip</DownloadLink>}>
      {files.data?.map((file) => (
        <details key={file.path} className="border-t border-line">
          <summary className="px-5 py-2.5 hover:bg-ground">
            <span className="font-mono text-sm [overflow-wrap:anywhere]">{file.path}</span>
            <span className="ml-2 text-sm text-muted">{file.size.toLocaleString("en")} bytes</span>
          </summary>
          <pre className="max-h-96 overflow-auto bg-ground px-5 py-3 text-[0.8125rem] leading-6">{file.content}</pre>
        </details>
      ))}
    </Panel>
  );
}

function ApplyFixes({ project, fixes }: { project: ProjectDetail; fixes: Fix[] }) {
  const navigate = useNavigate();
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set());
  const apply = useSend<Scan, { remediation_ids: string[] }>("POST", `/projects/${project.id}/apply`);
  const canApply = useCan("reviewer");
  // A fix is written against one version, so only fixes for the current version can be applied.
  const currentScans = new Set(project.scans.filter((s) => s.snapshot_id === project.current_snapshot_id).map((s) => s.id));
  const ready = fixes.filter((f) => f.status === "approved" && currentScans.has(f.scan_id));
  if (!ready.length) return null;
  const chosen = ready.filter((f) => !skipped.has(f.id));
  const toggle = (id: string) => {
    const next = new Set(skipped);
    if (!next.delete(id)) next.add(id);
    setSkipped(next);
  };
  return (
    <Panel
      title={`${plural(ready.length, "approved fix", "approved fixes")} ready to apply`}
      note="Fixes go into a separate working copy, which is then scanned again. The original upload stays as it is. Nothing is deployed."
    >
      <ul className="mb-4 space-y-2">
        {ready.map((fix) => (
          <li key={fix.id} className="flex gap-3">
            {canApply && (
              <input type="checkbox" className="mt-0.5 size-5 accent-accent" aria-label={`Apply ${fixTitle(fix)}`} checked={!skipped.has(fix.id)} onChange={() => toggle(fix.id)} />
            )}
            <span>
              <Link className="link" to={`/fixes/${fix.id}`}>{fixTitle(fix)}</Link>
              <span className="block text-sm text-muted">Approved by {fix.reviewed_by}</span>
            </span>
          </li>
        ))}
      </ul>
      <ErrorNotice error={apply.error} title="The fixes were not applied" />
      {canApply ? (
        <Button
          kind="primary" className="mt-3" busy={apply.isPending} disabled={!chosen.length}
          onClick={() => apply.mutate({ remediation_ids: chosen.map((f) => f.id) }, { onSuccess: (scan) => navigate(`/scans/${scan.id}`) })}
        >
          Apply {plural(chosen.length, "fix", "fixes")} and scan again
        </Button>
      ) : <p className="text-sm text-muted">A reviewer can apply these.</p>}
    </Panel>
  );
}

function Versions({ project }: { project: ProjectDetail }) {
  const [confirming, setConfirming] = useState(false);
  const revert = useSend("POST", `/projects/${project.id}/revert`);
  const canRevert = useCan("reviewer");
  const current = project.snapshots.find((s) => s.id === project.current_snapshot_id);
  return (
    <Panel title="Versions" actions={canRevert && current?.parent_id && <Button onClick={() => setConfirming(true)}>Go back one version</Button>}>
      <ol className="space-y-3">
        {project.snapshots.map((snapshot) => {
          const isCurrent = snapshot.id === project.current_snapshot_id;
          return (
            <li key={snapshot.id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
              <span className={cx(isCurrent && "font-semibold")}>{versionName(snapshot.kind)}{isCurrent && " (current)"}</span>
              <span className="text-sm text-muted">{when(snapshot.created_at)}</span>
              {snapshot.has_comparison && <Link className="link text-sm" to={`/comparisons/${snapshot.id}`}>Compare before and after</Link>}
            </li>
          );
        })}
      </ol>
      {confirming && (
        <Dialog title="Go back one version?" onClose={() => setConfirming(false)}>
          <p>The previous version becomes current again. The working copy and its scan stay in the history.</p>
          <div className="mt-3"><ErrorNotice error={revert.error} /></div>
          <div className="mt-5 flex justify-end gap-2">
            <Button onClick={() => setConfirming(false)}>Keep current version</Button>
            <Button kind="primary" busy={revert.isPending} onClick={() => revert.mutate(undefined, { onSuccess: () => setConfirming(false) })}>Go back one version</Button>
          </div>
        </Dialog>
      )}
    </Panel>
  );
}

export function ProjectPage() {
  const { id } = useParams();
  const project = useGet<ProjectDetail>(`/projects/${id}`, { poll: (d) => d.scans.some((s) => isPending(s.status)) });
  const fixes = useGet<Fix[]>(`/remediations?project_id=${id}`, { poll: (d) => d.some((f) => isPending(f.status)) });
  const rescan = useSend<Scan>("POST", `/projects/${id}/scans`);
  const canScan = useCan("analyst");
  return (
    <Loaded query={project}>
      {(data) => {
        const scan = data.latest_scan;
        const finished = scan?.status === "completed" || scan?.status === "partial";
        return (
          <Page
            title={data.name}
            back={["Projects", "/projects"]}
            meta={data.description || undefined}
            actions={
              <>
                {canScan && <Button busy={rescan.isPending} disabled={isPending(scan?.status)} onClick={() => rescan.mutate()}>Scan again</Button>}
                {scan && <ButtonLink kind="primary" to={`/scans/${scan.id}`}>{finished ? "View findings" : "View scan"}</ButtonLink>}
              </>
            }
          >
            <ErrorNotice error={rescan.error} title="The scan did not start" />
            <Panel title="Findings in the current version" actions={scan && <ScanBadge status={scan.status} />}>
              {finished && scan
                ? <div className="space-y-3"><SeverityBar counts={scan.severity_counts} /><SeverityLegend counts={scan.severity_counts} /></div>
                : <p className="text-sm text-muted">{scan?.error ?? "Results appear when the scan finishes."}</p>}
            </Panel>
            {fixes.data && <ApplyFixes project={data} fixes={fixes.data} />}
            <Panel title="Fixes" flush>
              {fixes.data?.length ? <FixTable fixes={fixes.data} hideProject /> : <Empty title="No fixes requested">Open the findings, select some, and request fixes for them.</Empty>}
            </Panel>
            <div className="grid gap-6 lg:grid-cols-2">
              <Versions project={data} />
              <Panel title="Report" note="Findings, fixes and the before and after comparison for this project.">
                <div className="flex flex-wrap gap-2">
                  {(["html", "json", "csv"] as const).map((f) => <DownloadLink key={f} href={`${API}/projects/${data.id}/report?format=${f}`}>Download {f.toUpperCase()}</DownloadLink>)}
                </div>
              </Panel>
            </div>
            <Panel title="Scans" flush><ScanTable scans={data.scans} hideProject /></Panel>
            {data.current_snapshot_id && <Files snapshotId={data.current_snapshot_id} />}
          </Page>
        );
      }}
    </Loaded>
  );
}

export function FixTable({ fixes, hideProject }: { fixes: Fix[]; hideProject?: boolean }) {
  return (
    <table className="table">
      <thead><tr><th>Fix</th><th>Status</th><th className="max-md:hidden">Requested by</th><th className="max-md:hidden">Requested</th></tr></thead>
      <tbody>
        {fixes.map((fix) => (
          <tr key={fix.id}>
            <td className="min-w-52">
              <Link className="link" to={`/fixes/${fix.id}`}>{fixTitle(fix)}</Link>
              <p className="font-mono text-[0.8125rem] text-muted [overflow-wrap:anywhere]">
                {!hideProject && <span className="font-sans">{fix.project_name}: </span>}{[...new Set(fix.issues.map((i) => i.resource))].join(", ")}
              </p>
            </td>
            <td><FixBadge status={fix.status} /></td>
            <td className="max-md:hidden">{fix.requested_by}</td>
            <td className="whitespace-nowrap text-muted max-md:hidden">{when(fix.created_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
