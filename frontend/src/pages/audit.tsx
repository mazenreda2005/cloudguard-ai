import { useState } from "react";
import { type AuditEntry, useCan, useGet, useSend } from "../api";
import { Button, Empty, ErrorNotice, Loaded, Notice, Page, Panel, plural, sentence, when } from "../ui";

const describe = (action: string) => sentence(action.replace("remediation", "fix").replace(".", ": "));

export function AuditPage() {
  // Each element is the entry to continue before; the last one is the page on screen.
  const [trail, setTrail] = useState<number[]>([]);
  const before = trail.at(-1);
  const page = useGet<{ items: AuditEntry[]; next_before: number | null }>(`/audit?limit=50${before ? `&before=${before}` : ""}`);
  const verify = useSend<{ ok: boolean; checked: number; broken_at: number | null }>("GET", "/audit/verify");
  const canVerify = useCan("reviewer");
  return (
    <Loaded query={page}>
      {(data) => (
        <Page title="Audit log" meta="Who did what, and when. Entries cannot be edited, and each one is chained to the one before it."
          actions={canVerify && <Button busy={verify.isPending} onClick={() => verify.mutate()}>Check for tampering</Button>}>
          <ErrorNotice error={verify.error} />
          {verify.data && (verify.data.ok
            ? <Notice tone="good" title="The log is intact">{plural(verify.data.checked, "entry", "entries")} checked.</Notice>
            : <Notice tone="bad" title={`The log was changed at entry ${verify.data.broken_at}`}>Treat this entry and all later ones as unreliable.</Notice>)}
          <Panel flush>
            {data.items.length ? (
              <table className="table">
                <thead><tr><th>Time</th><th>Person</th><th>Action</th><th>Details</th></tr></thead>
                <tbody>{data.items.map((e) => (
                  <tr key={e.id}><td className="whitespace-nowrap text-muted">{when(e.created_at)}</td><td className="[overflow-wrap:anywhere]">{e.actor}</td><td className="whitespace-nowrap">{describe(e.action)}</td>
                    <td className="min-w-40">{Object.keys(e.detail).length > 0 && <details><summary className="text-accent-strong">Show details</summary><pre className="mt-1 max-w-xl text-[0.8125rem] whitespace-pre-wrap [overflow-wrap:anywhere]">{JSON.stringify(e.detail, null, 2)}</pre></details>}</td></tr>
                ))}</tbody>
              </table>
            ) : <Empty title="No entries" />}
          </Panel>
          <div className="flex gap-2">
            <Button disabled={!trail.length} onClick={() => setTrail(trail.slice(0, -1))}>Newer</Button>
            <Button disabled={!data.next_before} onClick={() => data.next_before && setTrail([...trail, data.next_before])}>Older</Button>
          </div>
        </Page>
      )}
    </Loaded>
  );
}
