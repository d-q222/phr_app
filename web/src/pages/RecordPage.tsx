import { useCallback, useMemo, useState, type ReactNode } from "react";
import { api, send, type HealthRecord, type RecordType } from "../api/client";
import { dayOf, formatDate, today } from "../format";
import { Icon } from "../icons";
import { useApp } from "../people";
import { Period, useDateRange } from "../Report";
import { Load, messageOf, Notice, PageTitle, Table, isLocked, LateFailure, useIsLate, useLoad, type Column } from "../ui";
import { RecordForm } from "./RecordForm";

const ROWS_AT_FIRST = 20;

export function titleOf(type: RecordType, record: HealthRecord): string {
  const field = type.fields.find((item) => item.required && item.kind === "text") ?? type.fields.find((item) => item.kind === "choice");
  return String((field && record[field.name]) ?? `Record ${record.id}`);
}

type Filters = { search: string; choice: string; from: string; to: string };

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

type Props = { personId: number; type: RecordType; columns?: Column[]; intro?: string; isPart?: boolean; overview?: ReactNode; renderExtras?: (rows: HealthRecord[]) => ReactNode; onChange?: () => void };

export function RecordPage({ personId, type, columns = type.fields, intro, isPart, overview, renderExtras, onChange }: Props) {
  const { demo, announce } = useApp();
  const isLate = useIsLate();
  const [search, setSearch] = useState("");
  const [chosen, setChosen] = useState("");
  const range = useDateRange();
  const [editing, setEditing] = useState<{ record: HealthRecord | null } | null>(null);
  const [notice, setNotice] = useState<{ tone: "good" | "problem"; text: string } | null>(null);
  const path = { person_id: personId, table: type.table };
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/records/{table}", { params: { path: { person_id: personId, table: type.table } } })), [personId, type.table]);
  const records = useLoad(load);

  const date = type.fields.find((field) => field.kind === "date" || field.kind === "timestamp");
  const choice = type.fields.find((field) => field.kind === "choice");
  const { start, end } = range;
  const rows = useMemo(() => applyFilters(type, records.data ?? [], { search, choice: chosen, from: start ?? "", to: end ?? "" }), [type, records.data, search, chosen, start, end]);
  const isFiltered = Boolean(search || chosen || start || end);
  const clear = () => (setSearch(""), setChosen(""), range.clear());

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

  const add = !demo && (
    <button className="primary" onClick={() => setEditing({ record: null })}>
      <Icon name="plus" />
      Add {type.singular}
    </button>
  );

  return (
    <>
      {isPart ? (
        <header className="title-row">
          <h2>Every {type.singular} recorded</h2>
          {add}
        </header>
      ) : (
        <PageTitle title={type.title} action={add}>
          {intro}
        </PageTitle>
      )}
      {overview}
      {notice && <Notice tone={notice.tone}>{notice.text}</Notice>}
      <Load from={records} what={type.title}>
        {(all) => (
          <>
            {all.length > 0 && (
              <div className="toolbar">
                <span className="search">
                  <Icon name="search" />
                  <input
                    type="search"
                    aria-label={`Search ${type.title.toLowerCase()}`}
                    placeholder={`Search ${type.title.toLowerCase()}`}
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                  />
                </span>
                {choice && (
                  <select aria-label={choice.label} className={chosen ? "is-set" : undefined} value={chosen} onChange={(event) => setChosen(event.target.value)}>
                    <option value="">Any {choice.label.toLowerCase()}</option>
                    {choice.options?.filter(Boolean).map((option) => <option key={option}>{option}</option>)}
                  </select>
                )}
                {date && <Period range={range} hasAhead={all.some((row) => (dayOf(row[date.name]) ?? "") > today())} />}
              </div>
            )}
            {rows.length > 0 && (
              <>
                {isFiltered && (
                  <p className="quiet">
                    {rows.length} of {all.length} shown.{" "}
                    <button className="link" onClick={clear}>
                      Clear filters
                    </button>
                  </p>
                )}
                {renderExtras?.(rows)}
                <Table columns={columns} rows={rows} actions={demo ? undefined : actions} atFirst={ROWS_AT_FIRST} />
              </>
            )}
            {rows.length === 0 && (
              <p className="empty">
                {all.length > 0 ? "Nothing matches these filters. " : `Nothing recorded yet. ${demo ? "" : `Add the first ${type.singular} above.`}`}
                {all.length > 0 && (
                  <button className="link" onClick={clear}>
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
