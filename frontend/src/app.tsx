import { Activity, ClipboardCheck, FileDown, FolderGit2, Gauge, LayoutDashboard, ListChecks, LogOut, Menu, ScanSearch, ScrollText, Users, X } from "lucide-react";
import { useState } from "react";
import { createBrowserRouter, Link, NavLink, Outlet, useLocation } from "react-router";
import { ApiError, type Overview as OverviewData, type Role, request, queryClient, useCan, useGet, useMe, useSystem } from "./api";
import { AuditPage } from "./pages/audit";
import { EvaluationPage, EvaluationsPage } from "./pages/evaluation";
import { ComparisonPage, FixesPage, FixPage } from "./pages/fixes";
import { IssuePage } from "./pages/issue";
import { LoginPage } from "./pages/login";
import { OverviewPage } from "./pages/overview";
import { NewProjectPage, ProjectPage, ProjectsPage } from "./pages/projects";
import { ReportsPage } from "./pages/reports";
import { ScanPage, ScansPage } from "./pages/scans";
import { SystemPage, UsersPage } from "./pages/system";
import { cx, Loaded, Notice, Page } from "./ui";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/projects", label: "Projects", icon: FolderGit2 },
  { to: "/scans", label: "Scan history", icon: ScanSearch },
  { to: "/fixes", label: "Fixes", icon: ClipboardCheck },
  { to: "/evaluation", label: "Evaluation", icon: Gauge },
  { to: "/reports", label: "Reports", icon: FileDown },
  { to: "/audit", label: "Audit log", icon: ScrollText },
  { to: "/users", label: "People", icon: Users, role: "admin" as Role },
  { to: "/system", label: "System status", icon: Activity },
];

async function signOut() {
  await request("POST", "/auth/logout");
  queryClient.clear();
  window.location.assign("/");
}

function Navigation({ onNavigate }: { onNavigate: () => void }) {
  const isAdmin = useCan("admin");
  const waiting = useGet<OverviewData>("/overview").data?.remediations.proposed ?? 0;
  return (
    <nav aria-label="Main">
      <ul className="space-y-0.5">
        {NAV.filter((item) => !item.role || isAdmin).map(({ to, label, icon: Icon }) => (
          <li key={to}>
            <NavLink
              to={to}
              end={to === "/"}
              onClick={onNavigate}
              className={({ isActive }) =>
                cx("flex min-h-10 items-center gap-3 rounded-md px-3 text-[0.9375rem] transition-colors duration-100 focus-visible:outline-white",
                  isActive ? "bg-white/14 font-semibold text-white" : "text-[#c4d8e0] hover:bg-white/7 hover:text-white")}
            >
              <Icon aria-hidden size={18} />
              <span className="flex-1">{label}</span>
              {to === "/fixes" && waiting > 0 && (
                <span className="rounded-full bg-white px-2 text-xs leading-5 font-semibold text-deep">{waiting}<span className="sr-only"> need review</span></span>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function Layout() {
  const [open, setOpen] = useState(false);
  const me = useMe();
  const system = useSystem().data;
  const location = useLocation();
  if (me.error instanceof ApiError && me.error.status === 401) return <LoginPage />;
  return (
    <Loaded query={me}>
      {(user) => (
        <div className="min-h-screen lg:grid lg:grid-cols-[15rem_1fr]">
          <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-30 focus:m-2 focus:rounded focus:bg-surface focus:p-2">Skip to content</a>
          <div className="bg-deep text-white lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col lg:p-3">
            <div className="flex items-center justify-between px-4 py-3 lg:px-3 lg:pt-2 lg:pb-5">
              <Link to="/" className="flex items-center gap-2.5 text-lg font-semibold tracking-tight focus-visible:outline-white">
                <ListChecks aria-hidden size={22} className="text-[#7fb6ca]" />CloudGuard AI
              </Link>
              <button type="button" aria-expanded={open} aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)} className="grid size-11 place-items-center rounded-md hover:bg-white/10 focus-visible:outline-white lg:hidden">
                {open ? <X aria-hidden /> : <Menu aria-hidden />}
              </button>
            </div>
            <div className={cx("flex-1 flex-col justify-between gap-6 px-2 pb-4 lg:flex lg:px-0 lg:pb-0", open ? "flex" : "hidden")}>
              <Navigation onNavigate={() => setOpen(false)} />
              <div className="flex items-center justify-between gap-2 border-t border-white/15 px-3 pt-3 text-sm">
                <div className="min-w-0">
                  <p className="truncate" title={user.email}>{user.email}</p>
                  <p className="text-[#a9c4cf]">Signed in as {user.role}</p>
                </div>
                <button type="button" onClick={signOut} aria-label="Sign out" title="Sign out" className="grid size-10 shrink-0 place-items-center rounded-md hover:bg-white/10 focus-visible:outline-white">
                  <LogOut aria-hidden size={18} />
                </button>
              </div>
            </div>
          </div>
          <main id="main" key={location.pathname} className="min-w-0">
            {system?.llm_is_mock && (
              <p className="border-b border-[#ecd9a8] bg-warn-wash px-4 py-2 text-sm sm:px-8">
                <strong className="font-semibold text-warn">Mock provider.</strong> Explanations and fixes come from fixed rules, not from a language model. Scanner results are real.
              </p>
            )}
            <Outlet />
          </main>
        </div>
      )}
    </Loaded>
  );
}

function NotFound() {
  return (
    <Page title="Page not found">
      <Notice title="There is nothing at this address"><Link className="link" to="/">Go to the overview</Link></Notice>
    </Page>
  );
}

function Crashed() {
  return (
    <Page title="This page stopped working">
      <Notice tone="bad" title="The page could not be shown">Reload the page. If it happens again, note the address and what you did.</Notice>
    </Page>
  );
}

export const routes = [
  {
    element: <Layout />,
    errorElement: <Crashed />,
    children: [
      {
        errorElement: <Crashed />,
        children: [
          { path: "/", element: <OverviewPage /> },
          { path: "/projects", element: <ProjectsPage /> },
          { path: "/projects/new", element: <NewProjectPage /> },
          { path: "/projects/:id", element: <ProjectPage /> },
          { path: "/scans", element: <ScansPage /> },
          { path: "/scans/:id", element: <ScanPage /> },
          { path: "/issues/:id", element: <IssuePage /> },
          { path: "/fixes", element: <FixesPage /> },
          { path: "/fixes/:id", element: <FixPage /> },
          { path: "/comparisons/:id", element: <ComparisonPage /> },
          { path: "/evaluation", element: <EvaluationsPage /> },
          { path: "/evaluation/:id", element: <EvaluationPage /> },
          { path: "/reports", element: <ReportsPage /> },
          { path: "/audit", element: <AuditPage /> },
          { path: "/users", element: <UsersPage /> },
          { path: "/system", element: <SystemPage /> },
          { path: "*", element: <NotFound /> },
        ],
      },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
