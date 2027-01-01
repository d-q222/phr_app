import { useCallback, useState } from "react";
import { api, send, type HealthRecord, type Person, type RecordType, type Schemas } from "../api/client";
import { changeWords, happeningsNear, readingAt, testsOf, type Test } from "../charts/data";
import { FEWEST_TO_SLIDE, ResultChart } from "../charts/ResultChart";
import { Flag, isCritical } from "../flags";
import { countOf, dayInWords, dayNumber, dayOf, grouped, isFlagged, today } from "../format";
import { voiceOf } from "../people";
import { goTo, hrefFor, useRoute } from "../route";
import { Explain } from "./Explain";
import { Load, Table, useLoad, type Column } from "../ui";
import { useFolder, type Folder } from "./folder";
import { useHome } from "./Home";
import { QuestionBox } from "./Questions";
import { useEditor } from "./useEditor";
import "./care.css";

type Loaded = { labs: HealthRecord[]; readings: HealthRecord[]; medicines: HealthRecord[]; entries: HealthRecord[]; measures: Schemas["Measure"][] };

const isHere = (test: Test, name: string) => test.name.toLowerCase() === name.toLowerCase();

export function Results({ person }: { person: Person }) {
  const load = useCallback(async (): Promise<Loaded> => {
    const of = (table: RecordType["table"]) => send(api.GET("/api/people/{person_id}/records/{table}", { params: { path: { person_id: person.id, table } } }));
    const measures = send(api.GET("/api/people/{person_id}/measures", { params: { path: { person_id: person.id } } }));
    const [labs, readings, medicines, entries] = await Promise.all([of("lab_results"), of("wearable_records"), of("medications"), of("health_entries")]);
    return { labs, readings, medicines, entries, measures: await measures };
  }, [person.id]);
  const loaded = useLoad(load);
  const editor = useEditor(person, loaded.reload);
  const { detail } = useRoute();
  return (
    <>
      {editor.saved}
      <Load from={loaded} what="Results">
        {(data) => {
          const tests = testsOf(data.labs, data.readings);
          const flagged = tests.filter((test) => isFlagged(test.flag)).toSorted((a, b) => Number(isCritical(b.flag)) - Number(isCritical(a.flag)) || String(b.latestDate).localeCompare(String(a.latestDate)));
          const groups: [string, Test[]][] = [
            ["Flagged by the lab", flagged],
            ["Other lab results", tests.filter((test) => test.table === "lab_results" && !flagged.includes(test))],
            ["Home readings", tests.filter((test) => test.table === "wearable_records")],
          ];
          const ordered = groups.flatMap(([, items]) => items);
          const test = ordered.find((item) => isHere(item, detail)) ?? ordered[0];
          if (!test)
            return (
              <header className="no-visit">
                <h1>No results yet</h1>
                <p>Lab results and home readings show here, one at a time, with how each has changed.</p>
                {editor.open && (
                  <div className="actions-row">
                    <button className="primary" onClick={() => editor.open?.("lab_results")}>
                      Add a lab result
                    </button>
                    <button onClick={() => editor.open?.("wearable_records")}>Add a reading</button>
                  </div>
                )}
              </header>
            );
          return (
            <div className="results">
              <label className="test-picker">
                Test
                <select value={test.name} onChange={(event) => goTo(person.id, "results", event.target.value)}>
                  {groups.map(
                    ([title, items]) =>
                      items.length > 0 && (
                        <optgroup key={title} label={title}>
                          {items.map((item) => (
                            <option key={item.name}>{item.name}</option>
                          ))}
                        </optgroup>
                      ),
                  )}
                </select>
              </label>
              <nav className="tests" aria-label="Tests">
                {groups.map(
                  ([title, items]) =>
                    items.length > 0 && (
                      <div key={title}>
                        <h2>{title}</h2>
                        <ul>
                          {items.map((item) => (
                            <li key={item.name}>
                              <a href={hrefFor(person.id, "results", item.name)} aria-current={item === test ? "true" : undefined}>
                                <span>{item.name}</span>
                                <span className="test-value">
                                  {grouped(item.latestText)} {item.unit}
                                </span>
                              </a>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ),
                )}
              </nav>
              <TestDetail key={`${test.table} ${test.name}`} person={person} test={test} data={data} editor={editor} />
            </div>
          );
        }}
      </Load>
      {editor.form}
    </>
  );
}

const COLUMNS: Record<Test["table"], Column[]> = {
  lab_results: [
    { name: "lab_date", label: "Date", kind: "date" },
    { name: "text", label: "Result" },
    { name: "flag", label: "Lab flag" },
    { name: "range", label: "Lab's range" },
    { name: "notes", label: "Note", kind: "textarea" },
  ],
  wearable_records: [
    { name: "timestamp", label: "Date", kind: "timestamp" },
    { name: "text", label: "Reading" },
    { name: "source", label: "Source" },
  ],
};

function rangeOf({ reference_low: low, reference_high: high }: HealthRecord): string | null {
  if (low === null && high === null) return null;
  return low === null ? `up to ${high}` : high === null ? `from ${low}` : `${low} to ${high}`;
}

function TestDetail({ person, test, data, editor }: { person: Person; test: Test; data: Loaded; editor: ReturnType<typeof useEditor> }) {
  const { readings, unit, others } = test;
  const last = readings.at(-1);
  const [time, setTime] = useState(() => dayNumber(last?.date ?? today()));
  const index = readingAt(readings, time);
  const reading = readings[index];
  const near = reading ? happeningsNear(data.medicines, data.entries, time) : [];
  const chosenDay = new Date(time).toISOString().slice(0, 10);
  const isBetween = reading && dayOf(reading.date) !== chosenDay;
  const topic = data.measures.find((measure) => measure.name.toLowerCase() === test.name.toLowerCase());
  const rows = test.rows.map((row) => ({ ...row, text: `${row.result_value || (row.numeric_value ?? row.value ?? "")} ${row.unit ?? ""}`.trim(), range: rangeOf({ reference_low: null, reference_high: null, ...row }) }));
  return (
    <article className="test">
      <header>
        <h1>{test.name}</h1>
        <p className="value">
          {grouped(test.latestText) || "No result written"}
          {test.latestText && <span> {unit}</span>}
        </p>
        <p>
          <Flag flag={test.flag} /> {test.table === "lab_results" && !test.flag && "No flag from the lab. "}
          <span className="quiet">Newest, {dayInWords(test.latestDate)}</span>
        </p>
        {topic?.about && (
          <p className="what-it-is">
            {topic.about}{" "}
            {topic.learn && (
              <a href={topic.learn} target="_blank" rel="noreferrer">
                Learn more at MedlinePlus
              </a>
            )}
          </p>
        )}
      </header>
      {readings.length > 1 && reading && (
        <>
          <ResultChart name={test.name} unit={unit} readings={readings} chosen={index} time={time} onMove={setTime} />
          {readings.length >= FEWEST_TO_SLIDE && <p className="quiet small no-print">Drag the slider to move through time.</p>}
          <div className="moment" aria-live="polite">
            <div>
              <h2>{dayInWords(chosenDay)}</h2>
              {isBetween && <p className="quiet">The newest result then was from {dayInWords(reading.date)}.</p>}
              <p className="moment-value">
                {grouped(reading.text)} {unit} <Flag flag={reading.flag} />
              </p>
              <p>{changeWords(readings, index)}</p>
              {reading.low !== null && reading.high !== null && (
                <p className="quiet">
                  The lab's range, shaded on the chart, was {reading.low} to {reading.high}.
                </p>
              )}
              {reading.note && <p className="quiet">Note: {reading.note}</p>}
            </div>
            <div>
              <h2>Around that time</h2>
              {near.length === 0 && <p className="quiet">Nothing else was recorded within two weeks.</p>}
              <ul>
                {near.map((item) => (
                  <li key={`${item.date} ${item.text}`}>
                    <span className="quiet">{dayInWords(item.date)}</span> {item.text}
                  </li>
                ))}
              </ul>
              {near.length > 0 && <p className="quiet small">Listed because the dates are close, not because one caused the other.</p>}
            </div>
          </div>
        </>
      )}
      <Explain person={person} question={`What do the records say about ${test.name} over time?`} />
      <AskNext person={person} test={test} />
      <section>
        <h2>{countOf(test.rows.length, test.table === "lab_results" ? "result" : "reading")}</h2>
        {others > 0 && readings.length > 0 && <p className="quiet">{countOf(others, "is", "are")} not on the chart, because the date, number or unit does not fit it.</p>}
        <Table columns={(COLUMNS[test.table]).filter(({ name }) => rows.some((row) => (row as HealthRecord)[name]))} rows={rows} />
        <div className="actions-row more">
          {editor.open && <button onClick={() => editor.open?.(test.table)}>{test.table === "lab_results" ? "Add a lab result" : "Add a reading"}</button>}
          <a href={hrefFor(person.id, test.table)}>{test.table === "lab_results" ? "Search and edit all lab results" : "Search and edit all readings"}</a>
        </div>
      </section>
    </article>
  );
}

function AskNext({ person, test }: { person: Person; test: Test }) {
  const home = useHome(person);
  const folder = home.data?.folder;
  return folder ? <AskForm person={person} test={test} folder={folder} /> : null;
}

function AskForm({ person, test, folder }: { person: Person; test: Test; folder: Folder }) {
  const state = useFolder(person, folder);
  const { your } = voiceOf(person);
  const { provider, title, appointment_date: day } = folder.visit;
  return (
    <section className="ask-next">
      <h2>{provider ? `Ask ${provider}` : "Ask at the next visit"}</h2>
      {state.problem && <p className="problem">{state.problem}</p>}
      <QuestionBox state={state} label={`A question for ${title}, ${dayInWords(day)}`} start={`What does ${your === "your" ? "my" : your} ${test.name} result mean?`} />
    </section>
  );
}
