import type { ReactNode } from "react";
import type { Person } from "../api/client";
import { countOf, dayInWords, daysFromNow, weekdayOf, whenIs } from "../format";
import { Icon } from "../icons";
import { voiceOf } from "../people";
import { hrefFor } from "../route";
import { Notice } from "../ui";
import type { Folder, FolderState } from "./folder";
import "./care.css";

const isOff = (visit: Folder["visit"]) => visit.status === "Canceled" || visit.status === "Missed";

function visitTitle(person: Person, { visit, days_away }: Pick<Folder, "visit" | "days_away">): string {
  const { You, see } = voiceOf(person);
  const day = String(visit.appointment_date);
  const isPast = days_away < 0;
  const provider = String(visit.provider ?? "").replace(/^(Dr\.?|Doctor) /, "$1\u00A0");
  if (isOff(visit)) return `${provider ? `The visit with ${provider}` : visit.title} ${whenIs(day, days_away)} was ${String(visit.status).toLowerCase()}`;
  if (!provider) return `${visit.title} ${whenIs(day, days_away)}`;
  return isPast ? `${You} saw ${provider} on ${dayInWords(day)}` : `${You} ${see} ${provider} ${whenIs(day, days_away)}`;
}

export const readyCount = ({ sheets, questions }: Folder) => sheets.filter((sheet) => sheet.packed).length + (questions.length ? 1 : 0);

export function VisitFolder({ person, state, children, heading: Heading = "h1" }: { person: Person; state: FolderState; children: ReactNode; heading?: "h1" | "h2" }) {
  const { folder, problem, pack } = state;
  const { visit, days_away, sheets, questions } = folder;
  const day = String(visit.appointment_date);
  const ready = readyCount(folder);
  const all = sheets.length + 1;
  const place = [visit.provider && visit.title, visit.location].filter(Boolean).join(", ");
  return (
    <div className="visit-folder no-print">
      <div className="papers" aria-hidden="true">
        {Array.from({ length: all }, (_, index) => (
          <i key={index} className={index < ready ? "is-in" : undefined} />
        ))}
      </div>
      <p className="folder-tab">
        {weekdayOf(day)}, {dayInWords(day)}
      </p>
      <div className="folder-front">
        <div className="folder-words">
          <Heading>{visitTitle(person, folder)}</Heading>
          <p>
            {place && `${place}. `}
            {days_away > 1 && !isOff(visit) && `That is ${daysFromNow(days_away)}.`}
          </p>
          {visit.notes && (
            <p className="folder-note">
              <span>Your note</span> {visit.notes}
            </p>
          )}
          <div className="actions-row">{children}</div>
        </div>
        <div className="folder-sheet">
          <h2 aria-live="polite">{ready === all ? "Everything is in the folder" : `${ready} of ${all} in the folder`}</h2>
          {problem && <Notice tone="problem">{problem}</Notice>}
          <ul>
            <li>
              <a className="sheet-row" href={hrefFor(person.id, "visits", `${visit.id}`)} onClick={() => setTimeout(() => document.getElementById("questions")?.scrollIntoView(), 50)}>
                <span className={questions.length ? "tick is-ticked" : "tick"}>
                  <Icon name={questions.length ? "check" : "plus"} />
                </span>
                <span>
                  <strong>Questions to ask</strong>
                  <small>{questions.length ? `${countOf(questions.length, "question")} written` : "None yet. Pick from your records or write your own."}</small>
                </span>
                <Icon name="forward" />
              </a>
            </li>
            {sheets.map((sheet) => (
              <li key={sheet.id}>
                <label className="sheet-row">
                  <input type="checkbox" className="hidden" checked={sheet.packed} onChange={(event) => void pack(sheet.id, event.target.checked)} />
                  <span className={sheet.packed ? "tick is-ticked" : "tick"}>
                    <Icon name="check" />
                  </span>
                  <span>
                    <strong>{sheet.title}</strong>
                    <small>{sheet.summary}</small>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
