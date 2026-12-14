import { cx } from "./ui";

export interface DiffLine { kind: "add" | "remove" | "same" | "hunk"; old?: number; new?: number; text: string }
export interface DiffFile { path: string; lines: DiffLine[]; added: number; removed: number }

/** Read a unified diff as produced by the API. */
export function parseDiff(diff: string): DiffFile[] {
  const files: DiffFile[] = [];
  let file: DiffFile | undefined;
  let [oldLeft, newLeft, oldLine, newLine] = [0, 0, 0, 0];
  for (const line of diff.split("\n")) {
    // Inside a hunk, counts decide what a line is: code may itself start with "--- ".
    if (file && (oldLeft > 0 || newLeft > 0)) {
      const text = line.slice(1);
      if (line.startsWith("+")) {
        file.lines.push({ kind: "add", new: newLine++, text });
        file.added++;
        newLeft--;
      } else if (line.startsWith("-")) {
        file.lines.push({ kind: "remove", old: oldLine++, text });
        file.removed++;
        oldLeft--;
      } else if (!line.startsWith("\\")) {
        file.lines.push({ kind: "same", old: oldLine++, new: newLine++, text });
        oldLeft--;
        newLeft--;
      }
      continue;
    }
    const hunk = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line);
    if (hunk && file) {
      [oldLine, newLine] = [Number(hunk[1]), Number(hunk[3])];
      [oldLeft, newLeft] = [Number(hunk[2] ?? 1), Number(hunk[4] ?? 1)];
      file.lines.push({ kind: "hunk", text: `Line ${oldLine}` });
    } else if (line.startsWith("+++ ")) {
      file = { path: line.slice(4).replace(/^b\//, "").replace(/\t.*$/, ""), lines: [], added: 0, removed: 0 };
      files.push(file);
    }
  }
  return files;
}

const ROW = { add: "bg-[#e0f4ea]", remove: "bg-[#fdeceb]", same: "", hunk: "bg-[#eef3f5] text-muted" };
const SIGN = { add: "+", remove: "-", same: " ", hunk: "" };

export function Diff({ diff }: { diff: string }) {
  const files = parseDiff(diff);
  if (!files.length) return <p className="px-5 pb-5 text-sm text-muted">There are no changes to show.</p>;
  return files.map((file) => (
    <div key={file.path} className="border-t border-line">
      <p className="flex flex-wrap justify-between gap-2 px-5 py-2 text-sm">
        <span className="font-mono [overflow-wrap:anywhere]">{file.path}</span>
        <span className="text-muted">{file.added} added, {file.removed} removed</span>
      </p>
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- lets keyboard users scroll long lines */}
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`Changes in ${file.path}`}>
        <table className="w-full border-collapse font-mono text-[0.8125rem] leading-6">
          <tbody>
            {file.lines.map((line, i) => (
              // oxlint-disable-next-line react/no-array-index-key -- lines never reorder
              <tr key={i} className={ROW[line.kind]}>
                <td aria-hidden className="w-10 pr-2 pl-3 text-right text-muted select-none">{line.old}</td>
                <td aria-hidden className="w-10 pr-2 text-right text-muted select-none">{line.new}</td>
                <td className="w-4 text-center select-none">
                  {SIGN[line.kind]}
                  {line.kind === "add" && <span className="sr-only">Added: </span>}
                  {line.kind === "remove" && <span className="sr-only">Removed: </span>}
                </td>
                <td className="pr-5 whitespace-pre">{line.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  ));
}

export function CodeExcerpt({ lines, start, from, to, label }: { lines: string[]; start: number; from: number; to: number; label: string }) {
  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- lets keyboard users scroll long lines
    <div className="max-h-[28rem] overflow-auto border-t border-line" tabIndex={0} role="region" aria-label={label}>
      <table className="w-full border-collapse font-mono text-[0.8125rem] leading-6">
        <tbody>
          {lines.map((text, i) => {
            const number = start + i;
            const marked = number >= from && number <= to;
            return (
              <tr key={number} className={cx(marked && "bg-[#fff6df]")}>
                <td aria-hidden className={cx("w-12 border-l-4 pr-3 pl-2 text-right text-muted select-none", marked ? "border-[#f2a600]" : "border-transparent")}>{number}</td>
                <td className="pr-5 whitespace-pre">{text}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
