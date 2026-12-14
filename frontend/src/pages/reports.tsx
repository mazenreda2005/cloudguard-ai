import { Link } from "react-router";
import { API, type Project, useCan, useGet, useSend, useSystem } from "../api";
import { Button, DownloadLink, Empty, ErrorNotice, Loaded, Notice, Page, Panel } from "../ui";

export function ReportsPage() {
  const projects = useGet<Project[]>("/projects");
  const save = useSend<{ backend: string; locations: string[] }, string>("POST", (id) => `/projects/${id}/exports`);
  const canSave = useCan("analyst");
  const storage = useSystem().data?.storage_backend;
  return (
    <Loaded query={projects}>
      {(data) => (
        <Page title="Reports" meta="Findings, fixes, approvals and the before and after comparison of each project.">
          <ErrorNotice error={save.error} title="The report was not saved" />
          {save.data && <Notice tone="good" title={save.data.backend === "s3" ? "Saved to S3" : "Saved to the server's report folder"}><ul>{save.data.locations.map((l) => <li key={l} className="font-mono text-[0.8125rem]">{l}</li>)}</ul></Notice>}
          <Panel flush>
            {data.length ? (
              <table className="table">
                <thead><tr><th>Project</th><th>Download or save</th></tr></thead>
                <tbody>{data.map((p) => (
                  <tr key={p.id}><td><Link className="link" to={`/projects/${p.id}`}>{p.name}</Link></td>
                    <td><div className="flex flex-wrap gap-2">
                      {(["html", "json", "csv"] as const).map((f) => <DownloadLink key={f} href={`${API}/projects/${p.id}/report?format=${f}`}>{f.toUpperCase()}</DownloadLink>)}
                      {canSave && <Button busy={save.isPending && save.variables === p.id} onClick={() => save.mutate(p.id)}>Save files and report to {storage === "s3" ? "S3" : "server"}</Button>}
                    </div></td></tr>
                ))}</tbody>
              </table>
            ) : <Empty title="No projects to report on" />}
          </Panel>
        </Page>
      )}
    </Loaded>
  );
}
