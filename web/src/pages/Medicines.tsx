import { useCallback } from "react";
import { api, send, type HealthRecord, type Person } from "../api/client";
import { countOf, dayInWords, dayOf, today } from "../format";
import { Icon } from "../icons";
import { voiceOf } from "../people";
import { hrefFor } from "../route";
import { Load, Mark, useLoad } from "../ui";
import { useEditor } from "./useEditor";
import "./care.css";

const joined = (...parts: unknown[]) => parts.filter((part) => part && part !== "Unknown").join(", ");

function groupOf(row: HealthRecord): "now" | "unclear" | "ended" {
  const status = String(row.status ?? "").trim();
  if (status === "Active") return "now";
  if (status === "Unknown") return "unclear";
  const end = dayOf(row.end_date);
  return !status && !(end && end < today()) ? "now" : "ended";
}

function datesOf(row: HealthRecord): string {
  const [start, end] = [row.start_date, row.end_date].map((day) => day && dayInWords(day));
  if (start && end) return `${start} to ${end}`;
  return start ? `Since ${start}` : end ? `Until ${end}` : "No dates recorded";
}

export function Medicines({ person }: { person: Person }) {
  const load = useCallback(async () => {
    const of = (table: "medications" | "allergies") => send(api.GET("/api/people/{person_id}/records/{table}", { params: { path: { person_id: person.id, table } } }));
    const [medicines, allergies] = await Promise.all([of("medications"), of("allergies")]);
    return { medicines, allergies };
  }, [person.id]);
  const loaded = useLoad(load);
  const editor = useEditor(person, loaded.reload);
  const { You, take } = voiceOf(person);
  const edit = (table: string, row: HealthRecord, name: unknown) =>
    editor.open && (
      <button className="link quiet" aria-label={`Edit ${name}`} onClick={() => editor.open?.(table, row)}>
        Edit
      </button>
    );
  return (
    <>
      {editor.saved}
      <Load from={loaded} what="Medicines and allergies">
        {({ medicines, allergies }) => {
          const of = (group: string) => medicines.filter((row) => groupOf(row) === group);
          const [now, unclear, ended] = [of("now"), of("unclear"), of("ended")];
          return (
            <>
              <header className="title-row">
                <h1>{now.length ? `${You} ${take} ${countOf(now.length, "medicine")}` : "No current medicines recorded"}</h1>
                {editor.open && (
                  <button className="primary" onClick={() => editor.open?.("medications")}>
                    <Icon name="plus" />
                    Add a medicine
                  </button>
                )}
              </header>
              <div className="medicines">
                <div>
                  <ul className="taking">
                    {now.map((row) => (
                      <li key={String(row.id)}>
                        <Mark icon="medicines" />
                        <div>
                          <h2>{row.name}</h2>
                          <p className="how">{joined(row.dose, row.frequency) || "Dose not recorded"}</p>
                          <p className="quiet">{[row.reason, datesOf(row)].filter(Boolean).join(". ")}</p>
                          {row.notes && <p className="quiet">{row.notes}</p>}
                        </div>
                        {edit("medications", row, row.name)}
                      </li>
                    ))}
                  </ul>
                  {unclear.length > 0 && <Group title="Not clear if still taken" rows={unclear} edit={edit} />}
                  {ended.length > 0 && <Group title="Paused or stopped" rows={ended} edit={edit} />}
                  <p className="more">
                    <a href={hrefFor(person.id, "medications")}>Search and edit all medicines</a>
                  </p>
                </div>
                <section className="allergies" aria-label="Allergies">
                  <h2>Allergies</h2>
                  {allergies.length === 0 && <p className="quiet">None recorded.</p>}
                  <ul className="rows">
                    {allergies.map((row) => (
                      <li key={String(row.id)}>
                        <h3>{row.allergen}</h3>
                        <p>{joined(row.reaction, row.severity) || "Reaction not recorded"}</p>
                        {row.notes && <p className="quiet small">{row.notes}</p>}
                        {edit("allergies", row, row.allergen)}
                      </li>
                    ))}
                  </ul>
                  {editor.open && <button onClick={() => editor.open?.("allergies")}>Add an allergy</button>}
                </section>
              </div>
            </>
          );
        }}
      </Load>
      {editor.form}
    </>
  );
}

function Group({ title, rows, edit }: { title: string; rows: HealthRecord[]; edit: (table: string, row: HealthRecord, name: unknown) => React.ReactNode }) {
  return (
    <section>
      <h2>{title}</h2>
      <ul className="rows">
        {rows.map((row) => (
          <li key={String(row.id)} className="split">
            <div>
              <h3>{row.name}</h3>
              <p>{joined(row.status, row.dose, datesOf(row))}</p>
              {row.notes && <p className="quiet small">{row.notes}</p>}
            </div>
            {edit("medications", row, row.name)}
          </li>
        ))}
      </ul>
    </section>
  );
}
