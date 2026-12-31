import { useCallback, useMemo, useState, type ReactNode } from "react";
import { api, send, type HealthRecord, type RecordType } from "../api/client";
import { dayOf, formatDate } from "../format";
import { useApp } from "../people";
import { Load, messageOf, Notice, PageTitle, Table, isLocked, LateFailure, useIsLate, useLoad, type Column } from "../ui";
import { RecordForm } from "./RecordForm";

const ROWS_AT_FIRST = 100;

export function titleOf(type: RecordType, record: HealthRecord): string {
  const field = type.fields.find((item) => item.required && item.kind === "text") ?? type.fields.find((item) => item.kind === "choice");
  return String((field && record[field.name]) ?? `Record ${record.id}`);
}

type Filters = { search: string; choice: string; from: string; to: string };
const NO_FILTERS: Filters = { search: "", choice: "", from: "", to: "" };

export function applyFilters(type: RecordType, rows: HealthRecord[], { search, choice, from, to }: Filters): HealthRecord[] {
  const date = type.fields.find((field) => field.kind === "date" || field.kind === "timestamp")?.name;
  const choiceField = type.fields.find((field) => field.kind === "choice")?.name;
  const wanted = search.trim().toLowerCase();
  return rows.filter((row) => {
    if (wanted && !type.fields.some((field) => String(row[field.name] ?? "").toLowerCase().includes(wanted))) return false;
    if (choice && choiceField && row[choiceField] !== choice) return false;
    const day = date ? dayOf(row[date]) : null;
    return !day || ((!from || day >= from) && (!to || day <= to));
  });
}

type Props = { personId: number; type: RecordType; intro: string; heading?: ReactNode; renderExtras?: (rows: HealthRecord[]) => ReactNode; onChange?: () => void };

export function RecordPage({ personId, type, intro, heading, renderExtras, onChange }: Props) {
  const { demo, announce } = useApp();
  const isLate = useIsLate();
  const [filters, setFilters] = useState(NO_FILTERS);
  const [editing, setEditing] = useState<{ record: HealthRecord | null } | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [notice, setNotice] = useState<{ tone: "good" | "problem"; text: string } | null>(null);
  const path = { person_id: personId, table: type.table };
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/records/{table}", { params: { path: { person_id: personId, table: type.table } } })), [personId, type.table]);
  const records = useLoad(load);

  const columns: Column[] = type.fields;
  const date = type.fields.find((field) => field.kind === "date" || field.kind === "timestamp");
  const choice = type.fields.find((field) => field.kind === "choice");
  const rows = useMemo(() => applyFilters(type, records.data ?? [], filters), [type, records.data, filters]);
  const shown = showAll ? rows : rows.slice(0, ROWS_AT_FIRST);
  const isFiltered = Object.values(filters).some(Boolean);

  function finished(text: string, form: typeof editing = null) {
    setEditing((open) => (open === form ? null : open));
    setNotice({ tone: "good", text });
    records.reload();
    onChange?.();
  }

  async function setStatus(record: HealthRecord, status: string) {
    try {
      const target = { ...path, record_id: Number(record.id) };
      await send(api.PATCH("/api/people/{person_id}/records/{table}/{record_id}", { params: { path: target }, body: { status } }));
      finished(`${titleOf(type, record)} marked ${status.toLowerCase()}.`);
    } catch (error) {
      const name = titleOf(type, record);
      if (isLate(error))
        announce(<LateFailure error={error} personId={personId} sure={`${name} was not saved.`} unsure={`${name} may not have been saved.`} />, isLocked(error) ? null : personId);
      else setNotice({ tone: "problem", text: messageOf(error) });
    }
  }

  const actions = (record: HealthRecord) => (
    <div className="row-buttons">
      {type.table === "reminders" && record.status !== "Completed" && record.status !== "Dismissed" && (
        <>
          <button onClick={() => setStatus(record, "Completed")}>Mark complete</button>
          <button onClick={() => setStatus(record, "Dismissed")}>Dismiss</button>
        </>
      )}
      <button aria-label={`Edit ${titleOf(type, record)}${date ? `, ${formatDate(record[date.name])}` : ""}`} onClick={() => setEditing({ record })}>
        Edit
      </button>
    </div>
  );

  return (
    <>
      {heading ?? <PageTitle title={type.title}>{intro}</PageTitle>}
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
      <Load from={records} what={type.title}>
        {(all) => (
          <>
            <div className="toolbar">
              {all.length > 0 && (
                <>
                  <label>
                    Search
                    <input type="search" value={filters.search} onChange={(event) => setFilters({ ...filters, search: event.target.value })} />
                  </label>
                  {choice && (
                    <label>
                      {choice.label}
                      <select value={filters.choice} onChange={(event) => setFilters({ ...filters, choice: event.target.value })}>
                        <option value="">Any</option>
                        {choice.options?.filter(Boolean).map((option) => <option key={option}>{option}</option>)}
                      </select>
                    </label>
                  )}
                  {date && (
                    <>
                      <label>
                        From
                        <input type="date" value={filters.from} onChange={(event) => setFilters({ ...filters, from: event.target.value })} />
                      </label>
                      <label>
                        To
                        <input type="date" value={filters.to} onChange={(event) => setFilters({ ...filters, to: event.target.value })} />
                      </label>
                    </>
                  )}
                </>
              )}
              {!demo && (
                <button className="primary" onClick={() => setEditing({ record: null })}>
                  Add {type.singular}
                </button>
              )}
            </div>
            {rows.length > 0 && (
              <>
                {isFiltered && (
                  <p className="quiet">
                    {rows.length} of {all.length} shown.{" "}
                    <button className="link" onClick={() => setFilters(NO_FILTERS)}>
                      Clear filters
                    </button>
                  </p>
                )}
                {renderExtras?.(rows)}
                <Table columns={columns} rows={shown} actions={demo ? undefined : actions} />
                {shown.length < rows.length && <button onClick={() => setShowAll(true)}>Show all {rows.length}</button>}
              </>
            )}
            {rows.length === 0 && (
              <p className="empty">
                {all.length > 0 ? "Nothing matches these filters. " : `Nothing recorded yet. ${demo ? "" : `Add the first ${type.singular} above.`}`}
                {all.length > 0 && (
                  <button className="link" onClick={() => setFilters(NO_FILTERS)}>
                    Clear filters
                  </button>
                )}
              </p>
            )}
          </>
        )}
      </Load>
      {editing && (
        <RecordForm
          key={String(editing.record?.id ?? "new")}
          personId={personId}
          type={type}
          record={editing.record}
          onDone={(text) => finished(text, editing)}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  );
}
