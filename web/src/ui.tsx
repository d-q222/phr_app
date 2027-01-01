import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, UNEXPLAINED, type HealthRecord, type Value } from "./api/client";
import { Flag } from "./flags";
import { compareValues, formatDate, timeOf } from "./format";
import { Icon, type IconName } from "./icons";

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

export const PageIcon = createContext<IconName | undefined>(undefined);

export function PageTitle({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  const icon = useContext(PageIcon);
  return (
    <header className="page-title">
      {icon && <Mark icon={icon} />}
      <div>
        <h1>{title}</h1>
        {children && <p>{children}</p>}
      </div>
      {action}
    </header>
  );
}

type PickProps = { name?: string; icon?: IconName; checked: boolean; onChange: (checked: boolean) => void; children: string };

export const Pick = ({ name, icon, checked, onChange, children }: PickProps) => (
  <label className="pick">
    <input type={name ? "radio" : "checkbox"} name={name} checked={checked} onChange={(event) => onChange(event.target.checked)} />
    {icon && <Icon name={icon} />}
    {children}
  </label>
);

export const Mark = ({ icon }: { icon: IconName }) => (
  <span className="mark">
    <Icon name={icon} />
  </span>
);

export type Column = { name: string; label: string; kind?: string; read?: (row: HealthRecord) => Value };

const valueIn = (row: HealthRecord, { name, read }: Column) => (read ? read(row) : row[name]);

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
      Object.assign(element.style, { minHeight: `${element.offsetHeight}px`, overflow: "hidden" });
      element.classList.remove("cards");
      element.classList.toggle("cards", element.scrollWidth > element.clientWidth + 1);
      Object.assign(element.style, { minHeight: "", overflow: "" });
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  });
  return box;
}

type Order = { name: string; isReversed: boolean };

const isDate = ({ kind }: Column) => kind === "date" || kind === "timestamp";
const isBlank = (value: Value | undefined) => value === null || value === undefined || value === "";

function sorted(rows: HealthRecord[], column: Column | undefined, isReversed: boolean): HealthRecord[] {
  if (!column) return rows;
  const direction = isReversed ? -1 : 1;
  const placeLast = (value: Value | undefined) => (isBlank(value) ? 2 : isDate(column) && timeOf(value) === null ? 1 : 0);
  return rows.toSorted((a, b) => {
    const [left, right] = [valueIn(a, column), valueIn(b, column)];
    const last = placeLast(left);
    if (last || placeLast(right)) return last - placeLast(right);
    if (isDate(column)) return ((timeOf(left) ?? 0) - (timeOf(right) ?? 0)) * direction;
    return compareValues(left as string | number, right as string | number) * direction;
  });
}

export function Fold({ title, level: Heading = "h2", isOpen, children }: { title: string; level?: "h2" | "h3"; isOpen?: boolean; children: ReactNode }) {
  return (
    <details className="fold" open={isOpen}>
      <summary>
        <Heading>{title}</Heading>
      </summary>
      {children}
    </details>
  );
}

export function Table({ columns, rows: given, actions, atFirst = Infinity }: { columns: Column[]; rows: HealthRecord[]; actions?: (row: HealthRecord) => ReactNode; atFirst?: number }) {
  const box = useCardsWhenTight();
  const [order, setOrder] = useState<Order | null>(null);
  const [showAll, setShowAll] = useState(false);
  const chosen = columns.find(({ name }) => name === order?.name);
  const rows = sorted(given, chosen, order?.isReversed ?? false);
  const shown = showAll ? rows : rows.slice(0, atFirst);
  const canSort = given.length > 1;

  function sortBy(name: string) {
    if (order?.name !== name) setOrder({ name, isReversed: false });
    else setOrder(order.isReversed ? null : { name, isReversed: true });
  }

  return (
    <div ref={box}>
      {canSort && (
        <div className="sort-by no-print">
          <label>
            Sort by
            <select value={chosen?.name ?? ""} onChange={(event) => setOrder(event.target.value ? { name: event.target.value, isReversed: false } : null)}>
              <option value="">As listed</option>
              {columns.map((column) => (
                <option key={column.name} value={column.name}>
                  {column.label}
                </option>
              ))}
            </select>
          </label>
          {chosen && order && <button onClick={() => setOrder({ ...order, isReversed: !order.isReversed })}>Reverse the order</button>}
        </div>
      )}
      <table className="records">
        <thead>
          <tr>
            {columns.map((column) => {
              const direction = column !== chosen ? undefined : order?.isReversed ? "descending" : "ascending";
              return (
                <th key={column.name} scope="col" className={column.kind === "number" ? "number" : undefined} aria-sort={direction}>
                  {canSort ? (
                    <button className="sort" onClick={() => sortBy(column.name)}>
                      {column.label}
                      <svg viewBox="0 0 10 14" aria-hidden="true">
                        <path className={direction === "ascending" ? "on" : undefined} d="M5 1 9 6H1Z" />
                        <path className={direction === "descending" ? "on" : undefined} d="M5 13 1 8h8Z" />
                      </svg>
                    </button>
                  ) : (
                    column.label
                  )}
                </th>
              );
            })}
            {actions && (
              <th scope="col">
                <span className="hidden">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {shown.map((row, index) => (
            <tr key={String(row.id ?? index)}>
              {columns.map((column) => (
                <td key={column.name} data-label={column.label} className={classOf(column)}>
                  <Cell column={column} value={valueIn(row, column)} />
                </td>
              ))}
              {actions && <td className="actions">{actions(row)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {shown.length < rows.length && (
        <button className="show-all" onClick={() => setShowAll(true)}>
          Show all {rows.length}
        </button>
      )}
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
