import type { Person } from "../api/client";
import { formatDate } from "../format";
import { useApp } from "../people";
import { hrefFor } from "../route";
import { PageTitle } from "../ui";
import { RECORD_GROUPS } from ".";
import "./app-pages.css";
import "./care.css";

export function AllRecords({ person }: { person: Person }) {
  const { demo } = useApp();
  const facts = [
    ["Date of birth", formatDate(person.date_of_birth)],
    ["Sex", person.sex],
    ["Relationship", person.relationship],
    ["Emergency contact", person.emergency_contact],
  ];
  return (
    <>
      <PageTitle title="All records" />
      <div className="index">
        {RECORD_GROUPS.map((group) => (
          <section key={group.title}>
            <h2>{group.title}</h2>
            <ul>
              {group.pages.map((page) => (
                <li key={page.id}>
                  <a href={hrefFor(person.id, page.id)}>{page.title}</a>
                  <span>{page.intro}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <section>
        <h2>About {person.name}</h2>
        <dl className="facts">
          {facts.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd className={value ? undefined : "blank"}>{value || "Not recorded"}</dd>
            </div>
          ))}
        </dl>
        {person.notes && <p className="person-notes">{person.notes}</p>}
        {!demo && (
          <p className="more">
            <a href={hrefFor(null, "family")}>Change these details</a>
          </p>
        )}
      </section>
    </>
  );
}
