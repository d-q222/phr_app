import { useState, type FormEvent } from "react";
import { api, ApiError, send, type Field, type HealthRecord, type Problem, type RecordType } from "../api/client";
import { dayOf, today } from "../format";
import { useApp } from "../people";
import { Dialog, isLocked, LateFailure, messageOf, Notice, useIsLate } from "../ui";
import { titleOf } from "./RecordPage";

type Form = Record<string, string>;

function startingValues(type: RecordType, record: HealthRecord | null): Form {
  return Object.fromEntries(
    type.fields.map((field) => {
      if (record) return [field.name, String(record[field.name] ?? "")];
      if (field.kind === "choice") return [field.name, field.options?.[0] ?? ""];
      return [field.name, field.starts_today ? today() : ""];
    }),
  );
}

/** A half typed date leaves its input empty, which would read as "clear this date" or as nothing at all. */
export function unfinishedDates(form: HTMLFormElement): Problem[] {
  const dates = [...form.elements].filter((item): item is HTMLInputElement => item instanceof HTMLInputElement && item.type === "date");
  return dates.flatMap(({ name, value, validity }) => {
    if (validity.badInput) return [{ field: name, message: "Finish this date, or clear all of it." }];
    return value && value < "1000" ? [{ field: name, message: "Write the year with four digits." }] : [];
  });
}

type InputProps = { field: Field; original: string; value: string; problem?: string; onChange: (value: string) => void };

/** One labelled input. A value the usual input could not show, such as "last spring", is kept as text. */
export function FieldInput({ field, original, value, problem, onChange }: InputProps) {
  const isOddDate = field.kind === "date" && original !== "" && dayOf(original) !== original;
  const described = { name: field.name, "aria-invalid": Boolean(problem), "aria-describedby": problem ? `${field.name}-problem` : undefined };
  const shared = { ...described, value, required: field.required, onChange: (event: { target: { value: string } }) => onChange(event.target.value) };
  let input;
  if (field.kind === "choice") {
    const options = field.options ?? [];
    input = (
      <select {...shared} required={false}>
        {!options.includes(original) && <option value={original}>{original || "Not recorded"}</option>}
        {options.map((option) => (
          <option key={option} value={option}>
            {option || "Not recorded"}
          </option>
        ))}
      </select>
    );
  } else if (field.kind === "textarea") input = <textarea {...shared} rows={4} />;
  else if (field.kind === "date" && !isOddDate) input = <input {...shared} type="date" />;
  else input = <input {...shared} type="text" inputMode={field.kind === "number" ? "decimal" : undefined} />;
  return (
    <div className={field.kind === "textarea" ? "field wide" : "field"}>
      <label>
        <span>
          {field.label}
          {field.required && <span className="quiet"> (required)</span>}
        </span>
        {input}
      </label>
      {isOddDate && <p className="quiet">Kept as it was written. Use YYYY-MM-DD to replace it.</p>}
      {problem && (
        <p className="problem" id={`${field.name}-problem`}>
          {problem}
        </p>
      )}
    </div>
  );
}

type Props = { personId: number; type: RecordType; record: HealthRecord | null; onDone: (message: string) => void; onClose: () => void };

export function RecordForm({ personId, type, record, onDone, onClose }: Props) {
  const [original] = useState(() => startingValues(type, record));
  const [form, setForm] = useState(original);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const path = { person_id: personId, table: type.table };
  const isLate = useIsLate();
  const { announce } = useApp();
  const itemPath = "/api/people/{person_id}/records/{table}/{record_id}" as const;

  async function attempt(action: () => Promise<unknown>, message: string, verb = "saved") {
    setBusy(true);
    try {
      await action();
      onDone(message);
    } catch (error) {
      const name = titleOf(type, record ?? (form as HealthRecord));
      if (isLate(error))
        announce(<LateFailure error={error} personId={personId} sure={`${name} was not ${verb}.`} unsure={`${name} may not have been ${verb}.`} />, isLocked(error) ? null : personId);
      setProblems(error instanceof ApiError && error.problems.length ? error.problems : [{ field: null, message: messageOf(error) }]);
      setBusy(false);
      setConfirming(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const unfinished = unfinishedDates(event.currentTarget);
    if (unfinished.length) return setProblems(unfinished);
    if (!record) return attempt(() => send(api.POST("/api/people/{person_id}/records/{table}", { params: { path }, body: form })), `${titleOf(type, form as HealthRecord)} added.`);
    // Only what was edited is sent, so opening a record can never rewrite the rest of it.
    const body = Object.fromEntries(Object.entries(form).filter(([name, value]) => value !== original[name]));
    if (Object.keys(body).length === 0) return onClose();
    const target = { ...path, record_id: Number(record.id) };
    return attempt(() => send(api.PATCH(itemPath, { params: { path: target }, body })), "Changes saved.");
  }

  function remove() {
    const target = { ...path, record_id: Number(record!.id) };
    return attempt(() => send(api.DELETE(itemPath, { params: { path: target } })), `${titleOf(type, record!)} deleted.`, "deleted");
  }

  const general = problems.filter((problem) => problem.field === null);
  return (
    <Dialog title={record ? `Edit ${titleOf(type, record)}` : `Add ${type.singular}`} onClose={onClose}>
      <form onSubmit={save} noValidate>
        {general.length > 0 && <Notice tone="problem">{general.map((problem) => problem.message).join(" ")}</Notice>}
        <div className="fields">
          {type.fields.map((field) => (
            <FieldInput
              key={field.name}
              field={field}
              original={original[field.name] ?? ""}
              value={form[field.name] ?? ""}
              problem={problems.find((problem) => problem.field === field.name)?.message}
              onChange={(value) => setForm({ ...form, [field.name]: value })}
            />
          ))}
        </div>
        <div className="dialog-buttons">
          <button className="primary" disabled={busy}>
            {record ? "Save changes" : `Add ${type.singular}`}
          </button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          {record && !confirming && (
            <button type="button" className="danger" onClick={() => setConfirming(true)}>
              Delete
            </button>
          )}
        </div>
        {confirming && (
          <Notice tone="problem">
            <p>Delete this {type.singular}? It cannot be undone.</p>
            <button type="button" className="danger" disabled={busy} onClick={remove}>
              Yes, delete it
            </button>{" "}
            <button type="button" onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </Notice>
        )}
      </form>
    </Dialog>
  );
}
