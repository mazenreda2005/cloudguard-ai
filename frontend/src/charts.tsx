import { type ReactNode, useState } from "react";
import { type Counts, type Interval, SEVERITIES } from "./api";
import { cx, percent, plural, sentence, SEVERITY_FILL, total } from "./ui";

/** Adds a tooltip that appears for pointer and keyboard alike. */
export function Tip({ text, children, className, style }: { text: string; children?: ReactNode; className?: string; style?: React.CSSProperties }) {
  const [open, setOpen] = useState(false);
  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the handlers only show the tooltip
    <span
      role="img"
      aria-label={text}
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- keyboard users get the same details as hover
      tabIndex={0}
      onPointerEnter={() => setOpen(true)}
      onPointerLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      className={cx("relative block", className)}
      style={style}
    >
      {children}
      {open && (
        <span aria-hidden className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1.5 -translate-x-1/2 rounded bg-deep px-2 py-1 text-xs whitespace-nowrap text-white">
          {text}
        </span>
      )}
    </span>
  );
}

/** One project or scan, split by severity. Width shows the share of `max`. */
export function SeverityBar({ counts, max }: { counts: Counts; max?: number }) {
  const sum = total(counts);
  if (!sum) return <span className="text-sm text-muted">No findings</span>;
  return (
    <span className="flex h-3 w-full gap-0.5">
      {SEVERITIES.filter((s) => counts[s]).map((s) => (
        <Tip key={s} text={`${counts[s]} ${s}`} className="h-3 min-w-1" style={{ width: `${(counts[s] / (max ?? sum)) * 100}%` }}>
          <span className={cx("block h-full rounded-[3px]", SEVERITY_FILL[s])} />
        </Tip>
      ))}
    </span>
  );
}

export function SeverityLegend({ counts }: { counts?: Counts }) {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
      {SEVERITIES.map((s) => (
        <li key={s} className="inline-flex items-center gap-1.5">
          <span aria-hidden className={cx("size-2.5 rounded-[3px]", SEVERITY_FILL[s])} />
          {counts && <strong className="font-semibold tabular-nums">{counts[s]}</strong>}
          <span className="text-muted">{sentence(s)}</span>
        </li>
      ))}
    </ul>
  );
}

export interface Bar { label: string; value: number; detail?: string; interval?: Interval; emphasis?: boolean }

/** Horizontal bars for one measure. The label and value are always printed, so it doubles as its table. */
export function BarList({ bars, max, format = (v) => v.toLocaleString("en"), caption }: { bars: Bar[]; max?: number; format?: (value: number) => string; caption: string }) {
  const top = max ?? Math.max(...bars.map((b) => b.value), 1);
  return (
    <ul aria-label={caption} className="grid grid-cols-[minmax(6.5rem,max-content)_1fr_max-content] items-center gap-x-3 gap-y-2 text-sm">
      {bars.map((bar) => {
        const range = bar.interval ? `, 95% interval ${percent(bar.interval[0])} to ${percent(bar.interval[1])}` : "";
        return (
          <li key={bar.label} className="col-span-3 grid grid-cols-subgrid items-center">
            <span className={cx("max-w-44", bar.emphasis && "font-semibold")}>{bar.label}</span>
            <Tip text={`${bar.label}: ${format(bar.value)}${range}${bar.detail ? `, ${bar.detail}` : ""}`} className="h-6">
              <span aria-hidden className="absolute inset-y-0 left-0 w-px bg-line" />
              <span className={cx("absolute inset-y-1.5 left-0 rounded-r-[4px]", bar.emphasis === false ? "bg-[#9db3bd]" : "bg-accent")} style={{ width: `${(bar.value / top) * 100}%`, minWidth: bar.value ? 2 : 0 }} />
              {bar.interval && (
                <span aria-hidden className="absolute top-1/2 h-px bg-ink" style={{ left: `${(bar.interval[0] / top) * 100}%`, width: `${((bar.interval[1] - bar.interval[0]) / top) * 100}%` }}>
                  <span className="absolute -top-1 left-0 h-2 w-px bg-ink" />
                  <span className="absolute -top-1 right-0 h-2 w-px bg-ink" />
                </span>
              )}
            </Tip>
            <strong className="text-right font-semibold tabular-nums">{format(bar.value)}</strong>
          </li>
        );
      })}
    </ul>
  );
}

export interface Part { label: string; value: number; fill: string }

/** One whole split into parts, with every part named and counted below it. */
export function PartsBar({ parts, unit }: { parts: Part[]; unit: string }) {
  const sum = parts.reduce((n, p) => n + p.value, 0);
  if (!sum) return null;
  return (
    <div>
      <div className="flex h-7 gap-0.5">
        {parts.filter((p) => p.value).map((p) => (
          <Tip key={p.label} text={`${p.label}: ${p.value} of ${plural(sum, unit)}`} className="h-7 min-w-1" style={{ width: `${(p.value / sum) * 100}%` }}>
            <span className={cx("block h-full rounded", p.fill)} />
          </Tip>
        ))}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {parts.map((p) => (
          <li key={p.label} className="inline-flex items-center gap-1.5">
            <span aria-hidden className={cx("size-2.5 rounded-[3px]", p.fill)} />
            <strong className="font-semibold tabular-nums">{p.value}</strong>
            <span className="text-muted">{p.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
