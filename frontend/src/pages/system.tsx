import { type FormEvent, useState } from "react";
import { ROLES, type Role, type System, type User, useGet, useMe, useSend } from "../api";
import { Badge, Button, Dialog, ErrorNotice, Field, Loaded, MockBadge, Notice, Page, Panel, sentence, when } from "../ui";

const PROVIDER: Record<string, string> = { mock: "Mock rules", bedrock: "Amazon Bedrock", anthropic: "Anthropic API", openai_compatible: "OpenAI-compatible server" };

export function SystemPage() {
  const system = useGet<System>("/system", { poll: () => true });
  return (
    <Loaded query={system}>
      {(s) => {
        const facts: [string, React.ReactNode][] = [
          ["Language model", <span key="llm" className="inline-flex flex-wrap items-center gap-2">{PROVIDER[s.llm_provider] ?? s.llm_provider}{s.llm_is_mock && <MockBadge />}</span>],
          ["Tokens in the last 24 hours", `${s.llm_tokens_last_day.toLocaleString("en")} of ${s.llm_daily_token_limit.toLocaleString("en")} allowed`],
          ["Report storage", s.storage_backend === "s3" ? "Amazon S3" : "This server"],
          ["AWS region", s.aws_region],
          ["Own fixes need a second person", s.require_four_eyes ? "Yes" : "No"],
          ["Environment", sentence(s.environment)],
        ];
        return (
          <Page title="System status">
            {s.workers.some((w) => !w.online) && <Notice tone="bad" title="A worker is offline">Jobs wait until it is back. Check it with <code>docker compose ps</code>.</Notice>}
            <Panel title="Workers" flush>
              <table className="table">
                <thead><tr><th>Worker</th><th>State</th><th className="text-right">Jobs waiting</th><th>Last seen</th></tr></thead>
                <tbody>{s.workers.map((w) => <tr key={w.queue}><td>{w.queue === "scan" ? "Scanner, no internet access" : "Language model"}</td><td><Badge tone={w.online ? "good" : "bad"}>{w.online ? "Online" : "Offline"}</Badge></td><td className="text-right">{s.queued_jobs[w.queue] ?? 0}</td><td className="text-muted">{w.seen_at ? when(w.seen_at) : "Never"}</td></tr>)}</tbody>
              </table>
            </Panel>
            <Panel title="Settings" note="Set in the .env file on the server.">
              <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-[max-content_1fr]">{facts.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="max-sm:mb-2">{v}</dd></div>)}</dl>
            </Panel>
          </Page>
        );
      }}
    </Loaded>
  );
}

const CAN: Record<Role, string> = { viewer: "Read everything", analyst: "Also upload, scan and request fixes", reviewer: "Also approve, apply and go back", admin: "Also manage people" };

function AddPerson({ onClose }: { onClose: () => void }) {
  const add = useSend<User, { email: string; password: string; role: string }>("POST", "/users");
  const [problem, setProblem] = useState("");
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const [email, password, role] = ["email", "password", "role"].map((k) => String(form.get(k))) as [string, string, string];
    if (password.length < 12) return setProblem("Use at least 12 characters.");
    add.mutate({ email, password, role }, { onSuccess: onClose });
  };
  return (
    <Dialog title="Add a person" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <Field label="Email address" name="email" type="email" required autoComplete="off" />
        <Field label="First password" name="password" type="password" required autoComplete="new-password" hint="At least 12 characters. Share it in a safe way." error={problem} onChange={() => setProblem("")} />
        <label className="block"><span className="mb-1 block font-medium">Role</span><select name="role" className="field" defaultValue="viewer">{ROLES.map((r) => <option key={r} value={r}>{sentence(r)}: {CAN[r].toLowerCase()}</option>)}</select></label>
        <ErrorNotice error={add.error} title="The person was not added" />
        <div className="flex justify-end gap-2 pt-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" kind="primary" busy={add.isPending}>Add person</Button></div>
      </form>
    </Dialog>
  );
}

export function UsersPage() {
  const users = useGet<User[]>("/users");
  const me = useMe().data;
  const [adding, setAdding] = useState(false);
  const update = useSend<User, { id: string; role?: Role; is_active?: boolean }>("PATCH", (b) => `/users/${b.id}`);
  return (
    <Loaded query={users}>
      {(data) => (
        <Page title="People" actions={<Button kind="primary" onClick={() => setAdding(true)}>Add a person</Button>}>
          <ErrorNotice error={update.error} title="The change was not saved" />
          <Panel flush>
            <table className="table">
              <thead><tr><th>Email address</th><th>Role</th><th>State</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>{data.map((u) => (
                <tr key={u.id}><td className="[overflow-wrap:anywhere]">{u.email}{u.id === me?.id && " (you)"}</td>
                  <td><select aria-label={`Role of ${u.email}`} className="field min-w-32 py-1.5" value={u.role} disabled={update.isPending} onChange={(e) => update.mutate({ id: u.id, role: e.target.value as Role })}>{ROLES.map((r) => <option key={r} value={r}>{sentence(r)}</option>)}</select></td>
                  <td><Badge tone={u.is_active ? "good" : "neutral"}>{u.is_active ? "Active" : "Deactivated"}</Badge></td>
                  <td className="text-right"><Button kind={u.is_active ? "danger" : "secondary"} disabled={update.isPending} onClick={() => update.mutate({ id: u.id, is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Activate"}</Button></td></tr>
              ))}</tbody>
            </table>
          </Panel>
          <Panel title="Roles"><dl className="grid gap-x-8 gap-y-1 sm:grid-cols-[max-content_1fr]">{ROLES.map((r) => <div key={r} className="contents"><dt className="font-medium">{sentence(r)}</dt><dd className="max-sm:mb-2">{CAN[r]}</dd></div>)}</dl></Panel>
          {adding && <AddPerson onClose={() => setAdding(false)} />}
        </Page>
      )}
    </Loaded>
  );
}
