import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, UNEXPLAINED, type HealthRecord, type Value } from "./api/client";
import { formatDate, isFlagged } from "./format";

export type Loaded<T> = { data: T | null; error: string | null; reload: () => void };

export function useLoad<T>(load: () => Promise<T>): Loaded<T> {
  const [state, setState] = useState<{ from: () => Promise<T>; data: T | null; error: string | null } | null>(null);
  const latest = useRef({ turn: 0 });
  const reload = useCallback(() => {
    const counter = latest.current;
    const turn = ++counter.turn;
    load().then(
      (data) => turn === counter.turn && setState({ from: load, data, error: null }),
      (error: unknown) => turn === counter.turn && setState({ from: load, data: null, error: messageOf(error) }),
    );
  }, [load]);
  useEffect(() => {
    const counter = latest.current;
    reload();
    return () => void counter.turn++;
  }, [reload]);
  const current = state?.from === load ? state : null;
  return { data: current?.data ?? null, error: current?.error ?? null, reload };
}

export const isLocked = (error: unknown) => error instanceof ApiError && error.status === 423;

export function LateFailure({ error, personId, sure = "A change was not saved.", unsure = "A change may not have been saved." }: { error: unknown; personId?: number; sure?: string; unsure?: string }) {
  if (isLocked(error))
    return <Notice tone="problem">{personId ? `Profile ${personId}` : "The profile"} locked before a change was saved. Unlock it and enter the change again.</Notice>;
  const isSure = error instanceof ApiError && error.status > 0 && error.status < 500;
  return (
    <Notice tone="problem">
      {isSure ? sure : unsure} {messageOf(error)}
    </Notice>
  );
}

export function useIsLate(): (error: unknown) => boolean {
  const isShown = useIsShown();
  return useCallback((error) => !isShown() || isLocked(error), [isShown]);
}

export function useIsShown(): () => boolean {
  const shown = useRef(false);
  useEffect(() => {
    shown.current = true;
    return () => void (shown.current = false);
  }, []);
  return useCallback(() => shown.current, []);
}

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : UNEXPLAINED;
}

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

function Flag({ flag }: { flag: Value | undefined }) {
  if (!flag) return null;
  return <span className={isFlagged(flag) ? "flag flag-raised" : "flag"}>{flag}</span>;
}

export type Column = { name: string; label: string; kind?: string };

function Cell({ column, value }: { column: Column; value: Value | undefined }) {
  if (value === null || value === undefined || value === "") return <span className="blank">Not recorded</span>;
  if (column.name === "flag") return <Flag flag={value} />;
  if (column.kind === "date" || column.kind === "timestamp") return <>{formatDate(value)}</>;
  return <>{value}</>;
}

function classOf({ kind }: Column) {
  if (kind === "number") return "number";
  if (kind === "textarea") return "row-note";
  return kind === "date" || kind === "timestamp" ? "day" : undefined;
}

function useCardsWhenTight() {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const fit = () => {
      element.classList.remove("cards");
      element.classList.toggle("cards", element.scrollWidth > element.clientWidth + 1);
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  });
  return box;
}

export function Table({ columns, rows, actions }: { columns: Column[]; rows: HealthRecord[]; actions?: (row: HealthRecord) => ReactNode }) {
  const box = useCardsWhenTight();
  return (
    <div ref={box}>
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
              <td key={column.name} data-label={column.label} className={classOf(column)}>
                <Cell column={column} value={row[column.name]} />
              </td>
            ))}
            {actions && <td className="actions">{actions(row)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}

export function placeOf(element: Element | null): () => HTMLElement | null {
  const row = element?.closest("main tr, main li") ?? null;
  const rows = row?.parentElement ?? null;
  const index = row && rows ? [...rows.children].indexOf(row) : 0;
  return () => {
    if (element instanceof HTMLElement && element !== document.body && element.isConnected) return element;
    const next = row?.isConnected ? row : rows?.isConnected ? (rows.children[index] ?? rows.lastElementChild) : null;
    return next?.querySelector<HTMLElement>("button, a") ?? document.getElementById("content");
  };
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    const findPlace = placeOf(document.activeElement);
    if (element && !element.open) element.showModal?.();
    return () => {
      const isLost = document.activeElement === document.body || document.activeElement === document.getElementById("content");
      if (isLost || element?.contains(document.activeElement)) findPlace()?.focus();
    };
  }, []);
  return (
    <dialog ref={dialog} aria-label={title} onClose={onClose}>
      <h2>{title}</h2>
      {children}
    </dialog>
  );
}
