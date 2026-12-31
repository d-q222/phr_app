import { useState, type ReactNode } from "react";
import type { HealthRecord, Person, RecordType } from "../api/client";
import { useApp } from "../people";
import { Notice } from "../ui";
import { RecordForm } from "./RecordForm";

type Editing = { type: RecordType; record: HealthRecord | null };

export function useEditor(person: Person, onSaved: () => void) {
  const { recordTypes, demo } = useApp();
  const [editing, setEditing] = useState<Editing | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  function open(table: string, record: HealthRecord | null = null) {
    const type = recordTypes.find((item) => item.table === table);
    if (type) setEditing({ type, record });
  }

  const form: ReactNode = editing && (
    <RecordForm
      key={`${editing.type.table} ${editing.record?.id ?? "new"}`}
      personId={person.id}
      type={editing.type}
      record={editing.record}
      onDone={(text) => {
        setEditing((current) => (current === editing ? null : current));
        setSaved(text);
        onSaved();
      }}
      onClose={() => setEditing(null)}
    />
  );
  return { open: demo ? null : open, form, saved: saved && <Notice tone="good">{saved}</Notice> };
}
