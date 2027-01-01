import type { Person, Schemas } from "../api/client";
import { Icon } from "../icons";
import type { FolderState } from "../pages/folder";
import { hrefFor } from "../route";

export type Concern = Schemas["Concern"];

const WHEN: Record<Concern["urgency"], string> = { now: "Act on this now", soon: "Worth a call to the doctor", visit: "Worth raising at a visit" };

export function Concerns({ person, concerns, folder }: { person: Person; concerns: Concern[]; folder?: FolderState }) {
  const asked = new Set(folder?.folder.questions.map((question) => question.text));
  return (
    <ul className="concerns">
      {concerns.map((concern) => {
        const isAsked = asked.has(concern.ask) || (!folder && concern.asked);
        return (
          <li key={concern.id} className={`concern is-${concern.urgency}`}>
            <p className="concern-when">{WHEN[concern.urgency]}</p>
            <h3>{concern.title}</h3>
            <p>{concern.seen}</p>
            {concern.urgency !== "visit" && <p className="concern-why">{concern.why}</p>}
            <details>
              <summary>What to ask, and why</summary>
              {concern.urgency === "visit" && <p>{concern.why}</p>}
              <p className="concern-ask">{concern.ask}</p>
              <p>
                <a href={concern.learn} target="_blank" rel="noreferrer">
                  Read about this at MedlinePlus
                </a>
              </p>
            </details>
            {isAsked ? (
              <p className="concern-asked">
                <Icon name="check" />
                <span>
                  The question is <a href={folder ? hrefFor(person.id, "visits", Number(folder.folder.visit.id)) : hrefFor(person.id, "visits")}>in the visit folder</a>
                </span>
              </p>
            ) : (
              folder && (
                <button onClick={() => void folder.ask(concern.ask)}>
                  <Icon name="plus" />
                  Put the question in the visit folder
                </button>
              )
            )}
          </li>
        );
      })}
    </ul>
  );
}
