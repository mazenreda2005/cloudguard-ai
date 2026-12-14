import { AlertTriangle, CheckCircle2, CircleAlert, CircleDashed, CircleX, Clock3, Info, LoaderCircle, type LucideIcon } from "lucide-react";
import { type ComponentProps, type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router";
import { type Counts, type FixStatus, type JobStatus, type ScanStatus, SEVERITIES, type Severity, type Source } from "./api";

type Tone = "neutral" | "busy" | "good" | "warn" | "bad" | "accent";

export const cx = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(" ");
export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;
export const percent = (value: number | null | undefined) => (value == null ? "n/a" : `${(value * 100).toFixed(1)}%`);
export const when = (iso: string) =>
  new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
export const toolName = (tool: string) =>
  ({ checkov: "Checkov", kics: "KICS", trivy: "Trivy", ai: "AI review", cloudguard: "CloudGuard" })[tool] ?? tool;
export const total = (counts: Counts) => SEVERITIES.reduce((sum, s) => sum + (counts[s] ?? 0), 0);
export const sentence = (text: string) => (text.charAt(0).toUpperCase() + text.slice(1)).replaceAll(/[-_]/g, " ");

// --- status ------------------------------------------------------------------

const TONES: Record<Tone, string> = {
  neutral: "bg-[#e8eef1] text-[#3c4f59]",
  busy: "bg-accent-wash text-accent-strong",
  accent: "bg-accent-wash text-accent-strong",
  good: "bg-good-wash text-good",
  warn: "bg-warn-wash text-warn",
  bad: "bg-bad-wash text-bad",
};

export function Badge({ tone = "neutral", icon: Icon, children, title }: { tone?: Tone; icon?: LucideIcon; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[0.8125rem] font-medium whitespace-nowrap", TONES[tone])}>
      {Icon && <Icon aria-hidden size={14} className={cx(tone === "busy" && "animate-spin")} />}
      {children}
    </span>
  );
}

const SCAN: Record<ScanStatus, [string, Tone, LucideIcon]> = {
  queued: ["Waiting", "neutral", Clock3],
  running: ["Scanning", "busy", LoaderCircle],
  completed: ["Complete", "good", CheckCircle2],
  partial: ["Incomplete", "warn", AlertTriangle],
  failed: ["Failed", "bad", CircleX],
};
const FIX: Record<FixStatus, [string, Tone, LucideIcon]> = {
  generating: ["Being written", "busy", LoaderCircle],
  blocked: ["Blocked by safety checks", "warn", AlertTriangle],
  failed: ["Failed", "bad", CircleX],
  proposed: ["Needs review", "accent", CircleDashed],
  approved: ["Approved", "accent", CheckCircle2],
  rejected: ["Rejected", "neutral", CircleX],
  applied: ["Applied, not yet verified", "neutral", Clock3],
  verified: ["Verified by rescan", "good", CheckCircle2],
  unresolved: ["Not resolved", "warn", AlertTriangle],
  regressed: ["Caused a regression", "bad", CircleAlert],
};
const JOB: Record<JobStatus, [string, Tone, LucideIcon]> = {
  queued: ["Waiting", "neutral", Clock3],
  running: ["Running", "busy", LoaderCircle],
  done: ["Finished", "good", CheckCircle2],
  failed: ["Failed", "bad", CircleX],
};
const badge = ([label, tone, icon]: [string, Tone, LucideIcon]) => <Badge tone={tone} icon={icon}>{label}</Badge>;
export const ScanBadge = ({ status }: { status: ScanStatus }) => badge(SCAN[status]);
export const FixBadge = ({ status }: { status: FixStatus }) => badge(FIX[status]);
export const JobBadge = ({ status }: { status: JobStatus }) => badge(JOB[status]);
export const fixLabel = (status: FixStatus) => FIX[status][0];

export const SEVERITY_FILL: Record<Severity, string> = {
  critical: "bg-critical", high: "bg-high", medium: "bg-medium", low: "bg-low", info: "bg-info",
};
const LEVEL: Record<Severity, number> = { critical: 4, high: 3, medium: 2, low: 1, info: 0 };

/** Filled steps repeat what the colour says, so severity never depends on colour alone. */
export function SeverityTag({ severity }: { severity: Severity }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span aria-hidden className="flex items-end gap-0.5">
        {[1, 2, 3, 4].map((step) => (
          <span key={step} className={cx("w-1 rounded-[1px]", step <= LEVEL[severity] ? SEVERITY_FILL[severity] : "bg-line")} style={{ height: 4 + step * 2.5 }} />
        ))}
      </span>
      {sentence(severity)}
    </span>
  );
}

export const MockBadge = () => (
  <Badge tone="warn" icon={Info} title="Produced by fixed rules, not by a language model">Mock, not AI</Badge>
);

// --- layout ------------------------------------------------------------------

export function Page({ title, back, actions, meta, children }: { title: ReactNode; back?: [string, string]; actions?: ReactNode; meta?: ReactNode; children: ReactNode }) {
  useEffect(() => {
    if (typeof title === "string") document.title = `${title} | CloudGuard AI`;
  }, [title]);
  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-8 sm:py-8">
      {back && <p className="mb-2 text-sm"><Link className="link" to={back[1]}>{back[0]}</Link></p>}
      <header className="mb-6 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl">
          <h1 className="[overflow-wrap:anywhere]">{title}</h1>
          {meta && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm text-muted">{meta}</div>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </header>
      <div className="space-y-6">{children}</div>
    </div>
  );
}

export function Panel({ title, note, actions, flush, children, className }: { title?: ReactNode; note?: ReactNode; actions?: ReactNode; flush?: boolean; children: ReactNode; className?: string }) {
  return (
    <section className={cx("min-w-0 rounded-lg border border-line bg-surface", className)}>
      {title && (
        <div className={cx("flex flex-wrap items-start justify-between gap-3 px-5 pt-4", flush ? "pb-2" : "pb-3")}>
          <div className="min-w-0">
            <h2>{title}</h2>
            {note && <p className="mt-0.5 max-w-prose text-sm text-muted">{note}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={flush ? "relative overflow-x-auto" : cx("px-5 pb-5", !title && "pt-5")}>{children}</div>
    </section>
  );
}

const KIND = {
  primary: "bg-accent text-white border-accent hover:bg-accent-strong hover:border-accent-strong",
  secondary: "bg-surface text-ink border-[#a9b8c0] hover:bg-[#eaf0f3]",
  danger: "bg-surface text-bad border-[#dba3a3] hover:bg-bad-wash",
};
const BUTTON = "inline-flex min-h-10 items-center justify-center gap-2 rounded-md border px-4 py-1.5 font-medium transition-colors duration-100 disabled:cursor-not-allowed disabled:opacity-50";
type Kind = keyof typeof KIND;

export function Button({ kind = "secondary", busy, icon: Icon, children, className, ...rest }: ComponentProps<"button"> & { kind?: Kind; busy?: boolean; icon?: LucideIcon }) {
  return (
    <button type="button" {...rest} disabled={rest.disabled || busy} className={cx(BUTTON, KIND[kind], className)}>
      {busy ? <LoaderCircle aria-hidden size={16} className="animate-spin" /> : Icon && <Icon aria-hidden size={16} />}
      {children}
    </button>
  );
}
export function ButtonLink({ kind = "secondary", to, children }: { kind?: Kind; to: string; children: ReactNode }) {
  return <Link to={to} className={cx(BUTTON, KIND[kind])}>{children}</Link>;
}
export function DownloadLink({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} download className={cx(BUTTON, KIND.secondary)}>{children}</a>;
}

export function Notice({ tone = "neutral", title, children, actions }: { tone?: Tone; title?: string; children?: ReactNode; actions?: ReactNode }) {
  const Icon = tone === "bad" ? CircleAlert : tone === "warn" ? AlertTriangle : tone === "good" ? CheckCircle2 : Info;
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={cx("flex gap-3 rounded-lg px-4 py-3", TONES[tone])}>
      <Icon aria-hidden size={18} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 text-ink">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className="text-sm [overflow-wrap:anywhere]">{children}</div>}
        {actions && <div className="mt-2 flex flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function ErrorNotice({ error, title = "That did not work" }: { error: Error | null; title?: string }) {
  return error && <Notice tone="bad" title={title}>{error.message}</Notice>;
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="px-5 pt-3 pb-6">
      <p className="font-semibold">{title}</p>
      {children && <p className="mt-1 max-w-prose text-sm text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Shows loading and error states, then renders the data. */
export function Loaded<T>({ query, children }: { query: { data: T | undefined; error: Error | null; refetch: () => unknown }; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return children(query.data);
  if (query.error) {
    return (
      <div className="mx-auto max-w-6xl p-4 sm:p-8">
        <Notice tone="bad" title="This could not be loaded" actions={<Button onClick={() => query.refetch()}>Try again</Button>}>{query.error.message}</Notice>
      </div>
    );
  }
  return (
    <div role="status" aria-label="Loading" className="mx-auto max-w-6xl animate-pulse space-y-4 p-4 sm:p-8">
      <div className="h-7 w-64 rounded bg-line" />
      <div className="h-40 rounded-lg bg-line/60" />
    </div>
  );
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog ref={ref} onCancel={onClose} aria-label={title} className="m-auto w-[min(32rem,calc(100vw-2rem))] rounded-xl bg-surface p-6 text-ink shadow-2xl">
      <h2 className="mb-3">{title}</h2>
      {children}
    </dialog>
  );
}

export function Field({ label, hint, error, ...input }: ComponentProps<"input"> & { label: string; hint?: string; error?: string }) {
  const id = input.id ?? input.name;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block font-medium">{label}</label>
      <input {...input} id={id} aria-describedby={`${id}-note`} aria-invalid={error ? true : undefined} className={cx("field", error && "border-bad")} />
      <p id={`${id}-note`} className={cx("mt-1 text-sm", error ? "text-bad" : "text-muted")}>{error ?? hint}</p>
    </div>
  );
}

// --- domain pieces -----------------------------------------------------------

export function Sources({ sources }: { sources: Source[] }) {
  if (!sources.length) return null;
  return (
    <div>
      <h3 className="text-sm">Sources used</h3>
      <ul className="mt-1 space-y-0.5 text-sm">
        {sources.map((s) => (
          <li key={s.title}><a className="link" href={s.source_url} target="_blank" rel="noreferrer noopener">{s.title}</a></li>
        ))}
      </ul>
    </div>
  );
}

export const modelLine = (item: { is_mock: boolean; model: string; provider: string; input_tokens: number; output_tokens: number }) =>
  item.is_mock
    ? "Written by fixed rules for testing. No language model was used."
    : `Written by ${item.model || item.provider}, ${(item.input_tokens + item.output_tokens).toLocaleString("en")} tokens.`;
