import { useCallback, useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { Explorer, useBody, type BodyData } from "../body/Explorer";
import { Flag } from "../flags";
import { countOf, dayInWords, grouped, isFlagged } from "../format";
import { Icon } from "../icons";
import { hrefFor } from "../route";
import { voiceOf } from "../people";
import { Load, useLoad } from "../ui";
import { ConditionsGlance } from "./Conditions";
import { Days } from "./Days";
import { useFolder, type Folder, type FolderState } from "./folder";
import { LeftQuestions } from "./Questions";
import { ToDo } from "./ToDo";
import { useEditor } from "./useEditor";
import { VisitFolder } from "./VisitFolder";
import "./care.css";

type HomeData = Schemas["Home"];

export function useHome(person: Person) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/home", { params: { path: { person_id: person.id } } })), [person.id]);
  return useLoad(load);
}

export function Home({ person }: { person: Person }) {
  const home = useHome(person);
  const editor = useEditor(person, home.reload);
  return (
    <>
      {editor.saved}
      <Load from={home} what="Records">
        {(data) => <Overview person={person} data={data} editor={editor} reload={home.reload} />}
      </Load>
      {editor.form}
    </>
  );
}

function Overview({ person, data, editor, reload }: { person: Person; data: HomeData; editor: ReturnType<typeof useEditor>; reload: () => void }) {
  const { folder, days, to_do, flags, changes, left_questions } = data;
  if (!data.has_records) return <Start person={person} open={editor.open} />;
  return (
    <>
      {folder ? (
        <NextVisit key={`${folder.visit.id} ${folder.visit.appointment_date}`} person={person} folder={folder} />
      ) : (
        <>
          <Body person={person} />
          <NoVisit open={editor.open} />
        </>
      )}
      <Glance person={person} data={data} />
      <ConditionsGlance person={person} />
      <LeftQuestions person={person} left={left_questions} onAnswered={reload} />
      <div className="columns">
        <ToDo person={person} items={to_do} />
        <FlaggedBefore person={person} flags={flags} />
      </div>
      <Changes person={person} changes={changes} />
      <Days days={days} />
      <section className="learn">
        <h2>Stay healthy</h2>
        <p>Movement, sleep, food and checkups: what official guidelines advise for {person.name.split(" ")[0]}'s age, with small steps to try.</p>
        <a className="button" href={hrefFor(person.id, "healthy")}>
          See the advice
        </a>
      </section>
    </>
  );
}

function Glance({ person, data }: { person: Person; data: HomeData }) {
  const counts: [string, number, string][] = [
    ["Medicines taken now", data.medicines_now, "medicines"],
    ["Allergies", data.allergies, "allergies"],
    ["Tests the lab flags now", data.flags.filter((item) => item.current).length, "results"],
    ["Overdue", data.to_do.filter((item) => item.when === "overdue").length, "reminders"],
  ];
  return (
    <section aria-label="At a glance">
      <ul className="glance-counts">
        {counts.map(([label, count, page]) => (
          <li key={page}>
            <a href={hrefFor(person.id, page)}>
              <strong>{count}</strong> {label}
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Body({ person, folder }: { person: Person; folder?: FolderState }) {
  const body = useBody(person);
  const [selected, setSelected] = useState<BodyData["map"]["parts"][number]["id"] | null>(null);
  const { your } = voiceOf(person);
  return (
    <>
      <header className="home-title">
        <h1>What {your} records show</h1>
        <p className="quiet">Turn the body and pick a system or a part to look closer.</p>
      </header>
      <Load from={body} what="Body areas">
        {(data) => <Explorer person={person} data={data} folder={folder} selected={selected} onSelect={setSelected} />}
      </Load>
    </>
  );
}

function NextVisit({ person, folder }: { person: Person; folder: Folder }) {
  const state = useFolder(person, folder);
  return (
    <>
      <Body person={person} folder={state} />
      <section aria-label="Next visit">
        <VisitFolder person={person} state={state} heading="h2">
          <a className="button primary" href={hrefFor(person.id, "visits", Number(folder.visit.id))}>
            Open the folder
          </a>
        </VisitFolder>
      </section>
    </>
  );
}

type Open = ReturnType<typeof useEditor>["open"];

function NoVisit({ open }: { open: Open }) {
  return (
    <section className="no-visit">
      <h2>No visit is booked</h2>
      <p>When one is, this page helps gather what to take and what to ask.</p>
      {open && (
        <button className="primary" onClick={() => open("appointments")}>
          <Icon name="plus" />
          Add a visit
        </button>
      )}
    </section>
  );
}

function Start({ person, open }: { person: Person; open: Open }) {
  const first: [string, string, string][] = [
    ["medications", "Add a medicine", "What is taken now, with the dose."],
    ["allergies", "Add an allergy", "It goes on the emergency card."],
    ["appointments", "Add the next visit", "Home then helps you get ready for it."],
  ];
  return (
    <header className="no-visit">
      <h1>Start {person.name}'s record</h1>
      <p>Nothing is recorded yet. Any of these is a good first step.</p>
      {open && (
        <ul className="first-steps">
          {first.map(([table, label, why]) => (
            <li key={table}>
              <button onClick={() => open(table)}>{label}</button>
              <span className="quiet">{why}</span>
            </li>
          ))}
          <li>
            <a className="button" href={hrefFor(person.id, "files")}>
              Bring in a file
            </a>
            <span className="quiet">From a clinic, or a backup of this app.</span>
          </li>
        </ul>
      )}
    </header>
  );
}

const valueOf = (lab: HomeData["flags"][number]["latest"]) => [lab.result_value || lab.numeric_value, lab.unit].filter((part) => part !== null && part !== "").join(" ");

function FlaggedBefore({ person, flags }: { person: Person; flags: HomeData["flags"] }) {
  const before = flags.filter((item) => !item.current);
  if (!before.length) return null;
  return (
    <section aria-label="Flagged by the lab before">
      <h2>Flagged by the lab before</h2>
      <ul className="flag-list is-past">
        {before.map(({ test, flagged, latest }) => (
          <li key={`${test} ${latest.id}`}>
            <a href={hrefFor(person.id, "results", test)}>{test}</a>
            <Flag flag={flagged.flag} />
            <small>{`Flagged ${dayInWords(flagged.lab_date)}. Newest: ${valueOf(latest)}, ${dayInWords(latest.lab_date)}, ${latest.flag || "no flag"}.`}</small>
          </li>
        ))}
      </ul>
    </section>
  );
}

const CHANGES_SHOWN = 6;

function Changes({ person, changes }: { person: Person; changes: HomeData["changes"] }) {
  if (!changes.length) return null;
  return (
    <section aria-label="What has changed">
      <h2>What has changed</h2>
      <p className="quiet">From the first result to the newest. A change is not good or bad by itself.</p>
      <ul className="changes">
        {changes.slice(0, CHANGES_SHOWN).map((change) => (
          <li key={change.name}>
            <a href={hrefFor(person.id, "results", change.name)}>
              <strong>{change.name}</strong>
              <span className="was">
                {grouped(change.first)}
                <small>{dayInWords(change.first_date)}</small>
              </span>
              <span className="now">
                {grouped(change.latest)} <span className="unit">{change.unit}</span>
                <small>{dayInWords(change.latest_date)}</small>
              </span>
              <span className="by">
                {change.difference !== null && (change.difference === 0 ? "No change" : `${Math.abs(change.difference).toLocaleString("en-US")} ${change.difference < 0 ? "lower" : "higher"}`)}
                <small>{isFlagged(change.flag) ? <Flag flag={change.flag} /> : countOf(change.count, "result")}</small>
              </span>
            </a>
          </li>
        ))}
      </ul>
      {changes.length > CHANGES_SHOWN && (
        <p className="more">
          <a href={hrefFor(person.id, "results")}>All results</a>
        </p>
      )}
    </section>
  );
}
