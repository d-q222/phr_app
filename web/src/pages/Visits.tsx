import { useCallback } from "react";
import { api, send, type HealthRecord, type Person, type Schemas } from "../api/client";
import { Flag } from "../flags";
import { dayInWords, dayOf, formatDate, keyed, today } from "../format";
import { Icon } from "../icons";
import { hrefFor, useRoute } from "../route";
import { Load, Notice, useLoad } from "../ui";
import { useFolder, type Folder } from "./folder";
import { Questions } from "./Questions";
import { useEditor } from "./useEditor";
import { readyCount, VisitFolder } from "./VisitFolder";
import "./care.css";

const OVER = ["Completed", "Canceled", "Missed"];
const isAhead = (row: HealthRecord) => (dayOf(row.appointment_date) ?? "") >= today() && !OVER.includes(String(row.status));
const byDay = (a: HealthRecord, b: HealthRecord) => String(a.appointment_date).localeCompare(String(b.appointment_date)) || Number(a.id) - Number(b.id);

export function Visits({ person }: { person: Person }) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/records/{table}", { params: { path: { person_id: person.id, table: "appointments" } } })), [person.id]);
  const visits = useLoad(load);
  const editor = useEditor(person, visits.reload);
  const { detail } = useRoute();
  return (
    <>
      {editor.saved}
      <Load from={visits} what="Visits">
        {(all) => {
          const ahead = all.filter(isAhead).toSorted(byDay);
          const chosen = all.find((row) => String(row.id) === detail) ?? ahead[0];
          const earlier = all.filter((row) => !isAhead(row)).toSorted(byDay).toReversed();
          const addVisit = editor.open && (
            <button className={chosen ? undefined : "primary"} onClick={() => editor.open?.("appointments")}>
              <Icon name="plus" />
              Add a visit
            </button>
          );
          return (
            <>
              {chosen ? (
                <OneVisit key={`${chosen.id} ${chosen.appointment_date} ${chosen.updated_at ?? ""}`} person={person} visit={chosen} />
              ) : (
                <header className="no-visit">
                  <h1>No visit is booked</h1>
                  <p>Add the next one, and a folder of what to take and what to ask starts to fill.</p>
                  {addVisit}
                </header>
              )}
              <div className="columns no-print">
                {chosen && <VisitList title="Coming up" person={person} rows={ahead.filter((row) => row !== chosen)} none="Nothing else is booked." open={editor.open} />}
                <VisitList title="Earlier" person={person} rows={earlier.filter((row) => row !== chosen)} none="No earlier visits recorded." open={editor.open} />
              </div>
              <div className="actions-row more no-print">
                {chosen && addVisit}
                {editor.open && chosen && <button onClick={() => editor.open?.("appointments", chosen)}>Edit this visit</button>}
                <a href={hrefFor(person.id, "appointments")}>Search all visits</a>
              </div>
            </>
          );
        }}
      </Load>
      {editor.form}
    </>
  );
}

function VisitList({ title, person, rows, none, open }: { title: string; person: Person; rows: HealthRecord[]; none: string; open: ReturnType<typeof useEditor>["open"] }) {
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      {rows.length === 0 && <p className="quiet">{none}</p>}
      <ul className="rows">
        {rows.map((row) => (
          <li key={String(row.id)} className="dated">
            <Leaf day={dayOf(row.appointment_date)} />
            <div>
              <h3>{isAhead(row) ? <a href={hrefFor(person.id, "visits", Number(row.id))}>{row.title}</a> : row.title}</h3>
              <p>{[dayInWords(row.appointment_date), row.provider, OVER.slice(1).includes(String(row.status)) && row.status].filter(Boolean).join(", ")}</p>
              {row.notes && <p className="quiet small">{row.notes}</p>}
              {!isAhead(row) && open && (
                <button className="link quiet small" aria-label={`Edit ${row.title}, ${dayInWords(row.appointment_date)}`} onClick={() => open("appointments", row)}>
                  Edit
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Leaf({ day }: { day: string | null }) {
  const [month, date] = day ? formatDate(day).split(/[ ,]/) : ["", "?"];
  return (
    <span className="leaf" aria-hidden="true">
      <small>{month}</small>
      {date}
    </span>
  );
}

function OneVisit({ person, visit }: { person: Person; visit: HealthRecord }) {
  const id = Number(visit.id);
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/visits/{visit_id}", { params: { path: { person_id: person.id, visit_id: id } } })), [person.id, id]);
  const folder = useLoad(load);
  return (
    <Load from={folder} what="The folder">
      {(data) => <OpenFolder person={person} loaded={data} />}
    </Load>
  );
}

function OpenFolder({ person, loaded }: { person: Person; loaded: Folder }) {
  const state = useFolder(person, loaded);
  const ready = readyCount(state.folder);
  return (
    <>
      <VisitFolder person={person} state={state}>
        {ready ? (
          <button className="primary" onClick={() => window.print()}>
            <Icon name="print" />
            Print the folder
          </button>
        ) : (
          <p>Tick what to take. Then print it from here.</p>
        )}
      </VisitFolder>
      <Questions state={state} />
      <Handout person={person} folder={state.folder} />
    </>
  );
}

function LineText({ line }: { line: Schemas["Line"] }) {
  return (
    <li>
      {line.date && <span className="line-date">{formatDate(dayOf(line.date) ?? line.date)}</span>}
      <span>
        {line.name && <strong>{line.name}</strong>} {line.detail} <Flag flag={line.flag} />
        {line.note && <small>{line.note}</small>}
      </span>
    </li>
  );
}

function Handout({ person, folder }: { person: Person; folder: Folder }) {
  const { visit, since, since_last_visit, questions } = folder;
  const packed = folder.sheets.filter((sheet) => sheet.packed);
  return (
    <section className="handout" aria-label="What will be printed">
      <h2 className="no-print">What will be printed</h2>
      {!questions.length && !packed.length ? (
        <Notice>Tick something in the folder above, or add a question, and it shows here.</Notice>
      ) : (
        <div className="paper">
          <header>
            <h3>{person.name}</h3>
            <p>{[person.date_of_birth && `Born ${formatDate(person.date_of_birth)}`, visit.title, visit.provider, formatDate(visit.appointment_date)].filter(Boolean).join(", ")}</p>
          </header>
          {questions.length > 0 && (
            <div>
              <h3>Questions to ask</h3>
              <ol>
                {questions.map((question) => (
                  <li key={question.id}>{question.text}</li>
                ))}
              </ol>
            </div>
          )}
          {packed.map((sheet) => (
            <div key={sheet.id}>
              <h3>{sheet.title}</h3>
              {["readings", "notes", "visits"].includes(sheet.id) && (
                <p className="quiet small">
                  Since {formatDate(since)}
                  {since_last_visit && `, the last visit with ${visit.provider}`}.
                </p>
              )}
              {sheet.groups.map((group) => (
                <div key={group.heading}>
                  <h4>{group.heading}</h4>
                  <ul className={sheet.id === "readings" ? "lines lines-short" : "lines"}>
                    {keyed(group.lines, (line) => `${line.date} ${line.name} ${line.detail}`).map(([key, line]) => (
                      <LineText key={key} line={line} />
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          ))}
          <p className="quiet small">From a record this person keeps. Flags are the lab's own.</p>
        </div>
      )}
    </section>
  );
}
