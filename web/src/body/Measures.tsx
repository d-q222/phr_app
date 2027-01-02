import type { Person, Schemas } from "../api/client";
import { atHome } from "../charts/data";
import { Flag } from "../flags";
import { hrefFor } from "../route";
import { Spark } from "./Spark";
import "./body.css";

export function Measures({ person, measures }: { person: Person; measures: Schemas["Measure"][] }) {
  if (!measures.length) return null;
  return (
    <ul className="measures">
      {measures.map((measure) => (
        <li key={measure.id}>
          <div className="measure-top">
            <a href={hrefFor(person.id, "results", measure.kind === "reading" ? atHome(measure.name) : measure.name)}>{measure.name}</a>
            <span>
              <strong>{measure.latest}</strong> <Flag flag={measure.flag} />
            </span>
          </div>
          <Spark measure={measure} />
          <p>{measure.said}</p>
          {measure.about && <p className="quiet small">{measure.about}</p>}
        </li>
      ))}
    </ul>
  );
}
