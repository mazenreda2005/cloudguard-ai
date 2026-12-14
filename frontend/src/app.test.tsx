import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import type { FixDetail, Role } from "./api";
import { routes } from "./app";
import { parseDiff } from "./code";

type Reply = [status: number, body: unknown];
const calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[] = [];

function serve(replies: Record<string, Reply | (() => Reply)>) {
  calls.length = 0;
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    const path = url.replace("/api/v1", "");
    const body = typeof init.body === "string" ? (JSON.parse(init.body) as unknown) : init.body;
    calls.push({ method: init.method ?? "GET", path, body, headers: init.headers as Record<string, string> });
    const found = replies[`${init.method} ${path}`];
    const [status, payload] = typeof found === "function" ? found() : (found ?? [404, { detail: "Not found." }]);
    return Promise.resolve(new Response(JSON.stringify(payload), { status }));
  });
}

function open(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><RouterProvider router={createMemoryRouter(routes, { initialEntries: [path] })} /></QueryClientProvider>);
  return userEvent.setup();
}

const user = (role: Role) => ({ id: "u1", email: `${role}@example.com`, role, is_active: true, created_at: "2026-12-14T10:00:00Z" });
const issue = {
  id: "i1", scan_id: "s1", control_id: "rds.public_access", title: "RDS instance is public", severity: "critical", category: "network",
  file_path: "main.tf", resource: "aws_db_instance.db", start_line: 3, end_line: 3, tools: ["checkov", "trivy"],
};
const DIFF = "--- a/main.tf\n+++ b/main.tf\n@@ -1,3 +1,3 @@\n resource \"aws_db_instance\" \"db\" {\n-  publicly_accessible = true\n+  publicly_accessible = false\n }\n";
const fix = {
  id: "f1", project_id: "p1", project_name: "Shop", scan_id: "s1", status: "proposed", provider: "mock", model: "mock-rules-v1", is_mock: true,
  summary: "Turns off public access.", error: null, created_at: "2026-12-14T10:00:00Z", requested_by: "a@example.com", reviewed_by: null,
  reviewed_at: null, applied_snapshot_id: null, issues: [issue], rationale: "r", side_effects: "", diff: DIFF, diff_sha256: "a".repeat(64),
  guardrail_errors: [], sources: [], review_note: "", verification: null, input_tokens: 0, output_tokens: 0,
} as unknown as FixDetail;
const base = (role: Role) => ({ "GET /auth/me": [200, user(role)] as Reply, "GET /system": [200, { llm_is_mock: true, workers: [], queued_jobs: {} }] as Reply });

const folderFile = (path: string) =>
  Object.defineProperty(new File(["a = 1"], path.split("/").at(-1) ?? ""), "webkitRelativePath", { value: path });

afterEach(cleanup);

describe("parseDiff", () => {
  it("counts lines and keeps numbers right", () => {
    const [file] = parseDiff(DIFF);
    expect(file).toMatchObject({ path: "main.tf", added: 1, removed: 1 });
    expect(file?.lines.map((l) => [l.kind, l.old, l.new])).toEqual([["hunk", undefined, undefined], ["same", 1, 1], ["remove", 2, undefined], ["add", undefined, 2], ["same", 3, 3]]);
  });
  it("does not mistake changed code for a file header", () => {
    const [file, ...rest] = parseDiff("--- a/x.tf\n+++ b/x.tf\n@@ -1,1 +1,1 @@\n--- old\n+++ new\n");
    expect(rest).toEqual([]);
    expect(file?.lines.slice(1).map((l) => [l.kind, l.text])).toEqual([["remove", "-- old"], ["add", "++ new"]]);
  });
  it("handles several files and new files", () => {
    expect(parseDiff(`${DIFF}--- a/b.tf\n+++ b/b.tf\n@@ -0,0 +1 @@\n+x = 1\n`).map((f) => f.path)).toEqual(["main.tf", "b.tf"]);
  });
});

describe("sign-in", () => {
  it("explains missing input, then shows the server's reason", async () => {
    serve({ "GET /auth/me": [401, { detail: "Sign in first." }], "POST /auth/login": [401, { detail: "The email address or password is not correct." }] });
    const ui = open("/");
    await ui.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Enter your email address.")).toBeTruthy();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await ui.type(screen.getByLabelText("Email address"), "a@example.com");
    await ui.type(screen.getByLabelText("Password"), "wrong");
    await ui.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("The email address or password is not correct.")).toBeTruthy();
    expect(calls.at(-1)?.headers["X-Requested-With"]).toBe("cloudguard");
  });
});

describe("fix review", () => {
  it("sends the hash of the changes on screen with the approval", async () => {
    let current = fix;
    serve({
      ...base("reviewer"),
      "GET /remediations/f1": () => [200, current],
      "POST /remediations/f1/approve": () => [200, (current = { ...fix, status: "approved", reviewed_by: "reviewer@example.com", reviewed_at: "2026-12-14T11:00:00Z" })],
    });
    const ui = open("/fixes/f1");
    const changes = await screen.findByRole("region", { name: "Changes in main.tf" });
    expect(within(changes).getByText(/publicly_accessible = false/)).toBeTruthy();
    expect(screen.getAllByText("Mock, not AI").length).toBeGreaterThan(0);
    await ui.type(screen.getByLabelText("Note (optional)"), "Checked");
    await ui.click(screen.getByRole("button", { name: "Approve fix" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Apply fix and scan again" })).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ diff_sha256: "a".repeat(64), note: "Checked" });
  });

  it("gives analysts no approve button", async () => {
    serve({ ...base("analyst"), "GET /remediations/f1": [200, fix] });
    open("/fixes/f1");
    expect(await screen.findByText("Waiting for a reviewer")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve fix" })).toBeNull();
  });

  it("does not offer your own fix for approval when a second person is required", async () => {
    const own = { ...fix, requested_by: "reviewer@example.com" };
    const system = { llm_is_mock: true, workers: [], queued_jobs: {}, require_four_eyes: true };
    serve({ ...base("reviewer"), "GET /system": [200, system], "GET /remediations/f1": [200, own] });
    open("/fixes/f1");
    expect(await screen.findByText(/a different reviewer must approve it/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve fix" })).toBeNull();
    expect(screen.getByRole("button", { name: "Reject fix" })).toBeTruthy();
  });

  it("warns about regressions", async () => {
    const verification = { scan_id: "s2", fixed: [issue.title], not_fixed: [], unverified: [], tools: ["trivy"], regressions: [{ title: "Backups are off", severity: "high", resource: "aws_db_instance.db" }] };
    serve({ ...base("viewer"), "GET /remediations/f1": [200, { ...fix, status: "regressed", applied_snapshot_id: "n2", verification }] });
    open("/fixes/f1");
    expect(await screen.findByText("This fix introduced 1 new finding")).toBeTruthy();
    expect(screen.queryByText("The finding is gone after a new scan")).toBeNull();
  });
});

describe("upload", () => {
  it("keeps folder paths and leaves out files that cannot be scanned", async () => {
    serve({ ...base("analyst"), "POST /projects": [201, { project_id: "p1", scan_id: "s1" }] });
    const ui = open("/projects/new");
    await ui.upload(await screen.findByLabelText("Choose a folder"), [folderFile("infra/net/main.tf"), folderFile("infra/readme.md"), folderFile("infra/.terraform/x.tf")]);
    expect(screen.getByText("1 file ready, 2 skipped because they cannot be scanned")).toBeTruthy();
    expect(screen.getByLabelText<HTMLInputElement>("Project name").value).toBe("infra");
    await ui.click(screen.getByRole("button", { name: "Upload and scan" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const sent = calls.find((c) => c.method === "POST")?.body as FormData;
    expect((sent.getAll("files") as File[]).map((f) => f.name)).toEqual(["infra/net/main.tf"]);
  });
});
