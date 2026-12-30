import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, type HealthRecord, type Value } from "./api/client";
import { formatDate, isFlagged } from "./format";

export type Loaded<T> = { data: T | null; error: string | null; reload: () => void };

/** Load something and load it again on request. A reply that arrives after a newer request is dropped. */
export function useLoad<T>(load: () => Promise<T>, dependencies: unknown[]): Loaded<T> {
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  const latest = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, dependencies);
  const reload = useCallback(() => {
    const turn = ++latest.current;
    run().then(
      (data) => turn === latest.current && setState({ data, error: null }),
      (error: unknown) => turn === latest.current && setState({ data: null, error: messageOf(error) }),
    );
  }, [run]);
  useEffect(() => {
    setState({ data: null, error: null });
    reload();
    return () => void latest.current++;
  }, [reload]);
  return { ...state, reload };
}

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Nothing was changed.";
}

/** Show what loaded, or say plainly that it did not. A failure must never look like an empty record. */
export function Load<T>({ from, what, children }: { from: Loaded<T>; what: string; children: (data: T) => ReactNode }) {
  if (from.error)
    return (
      <Notice tone="problem">
        {what} could not be loaded. This does not mean there are none. {from.error}{" "}
        <button className="link" onClick={from.reload}>
          Try again
        </button>
      </Notice>
    );
  if (from.data === null) return <p className="quiet">Loading</p>;
  return <>{children(from.data)}</>;
}

export function Notice({ tone = "plain", children }: { tone?: "plain" | "problem" | "good"; children: ReactNode }) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "problem" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="page-title">
      <h1>{title}</h1>
      {children && <p>{children}</p>}
    </header>
  );
}

/** The flag exactly as the source gave it. */
export function Flag({ flag }: { flag: Value | undefined }) {
  if (!flag) return null;
  return <span className={isFlagged(flag) ? "flag flag-raised" : "flag"}>{flag}</span>;
}

export type Column = { name: string; label: string; kind?: string };

export function Cell({ column, value }: { column: Column; value: Value | undefined }) {
  if (value === null || value === undefined || value === "") return <span className="blank">Not recorded</span>;
  if (column.name === "flag") return <Flag flag={value} />;
  if (column.kind === "date" || column.kind === "timestamp") return <>{formatDate(value)}</>;
  return <>{value}</>;
}

/** Rows of records. On a phone each row becomes a card, so every value keeps its label. */
export function Table({ columns, rows, actions }: { columns: Column[]; rows: HealthRecord[]; actions?: (row: HealthRecord) => ReactNode }) {
  return (
    <table className="records">
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column.name} scope="col" className={column.kind === "number" ? "number" : undefined}>
              {column.label}
            </th>
          ))}
          {actions && (
            <th scope="col">
              <span className="hidden">Actions</span>
            </th>
          )}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, index) => (
          <tr key={String(row.id ?? index)}>
            {columns.map((column) => (
              <td key={column.name} data-label={column.label} className={column.kind === "number" ? "number" : undefined}>
                <Cell column={column} value={row[column.name]} />
              </td>
            ))}
            {actions && <td className="actions">{actions(row)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A modal built on the browser's own dialog, which traps focus and closes on Escape. */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal?.();
  }, []);
  return (
    <dialog ref={dialog} aria-label={title} onClose={onClose}>
      <h2>{title}</h2>
      {children}
    </dialog>
  );
}
