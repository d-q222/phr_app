import { useState, type ReactNode, type SVGProps } from "react";
import { api, send, type HealthRecord, type Person, type Schemas } from "../api/client";
import type { paths } from "../api/schema";
import { MissingNumbers, RecordTrend, SeverityChart, Undated } from "../charts/Charts";
import { missingNumbers, severityPoints, trendPoints, uncharted, undatedCount, type Records } from "../charts/data";
import { formatDate } from "../format";
import { Load, PageTitle, Table, useLoad, type Column } from "../ui";

type Part = Schemas["BodyPart"];
type BodyRecord = Schemas["BodyRecord"];
type PartId = paths["/api/people/{person_id}/body-map/{part}"]["get"]["parameters"]["path"]["part"];

export function BodyMap({ person }: { person: Person }) {
  const parts = useLoad(() => send(api.GET("/api/body-parts")), []);
  const [selected, setSelected] = useState("");
  return (
    <>
      <PageTitle title="Body map">Records grouped by the part of the body they are commonly kept for.</PageTitle>
      <Load from={parts} what="Body areas">
        {(all) => {
          const part = all.find((item) => item.id === selected);
          return (
            <div className="body-map">
              <Figure parts={all} selected={selected} onSelect={setSelected} />
              <div>
                <label className="chart-select">
                  Body part
                  <select value={selected} onChange={(event) => setSelected(event.target.value)}>
                    <option value="">Choose a body part</option>
                    {all.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </select>
                </label>
                {part ? <Area key={part.id} personId={person.id} part={part} /> : <p className="quiet">Select a region of the figure, or choose one above, to see its records.</p>}
              </div>
            </div>
          );
        }}
      </Load>
    </>
  );
}

type Choice = { parts: Part[]; selected: string; onSelect: (id: string) => void };

function Organ({ id, parts, selected, onSelect, children, ...rest }: Choice & { id: string; children: ReactNode } & Omit<SVGProps<SVGGElement>, "onSelect">) {
  const part = parts.find((item) => item.id === id);
  if (!part) return null;
  return (
    <g
      {...rest}
      id={id}
      role="button"
      tabIndex={0}
      aria-label={part.name}
      aria-pressed={selected === id}
      onClick={() => onSelect(id)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        onSelect(id);
      }}
    >
      {children}
    </g>
  );
}

/** assets/body_map_front.svg redrawn: the same shapes and ids. */
function Figure(shared: Choice) {
  return (
    <svg className="body-figure" viewBox="140 22 240 692" role="group" aria-label="Front view body map">
      <Organ id="general_body" {...shared}>
        <circle className="body" cx="260" cy="83" r="53"/>
        <path className="body" d="M195 140 Q260 116 325 140 L350 395 318 705 270 705 260 425 250 705 202 705 170 395Z"/>
      </Organ>
      <Organ id="brain" {...shared}>
        <ellipse className="organ" fill="#d7a8db" cx="260" cy="73" rx="35" ry="25"/>
      </Organ>
      <Organ id="thyroid" {...shared}>
        <path className="organ" fill="#e6b36d" d="M245 137 Q260 150 275 137 L270 158 Q260 150 250 158Z"/>
      </Organ>
      <Organ id="lungs" {...shared}>
        <ellipse className="organ" fill="#8bc9d1" cx="225" cy="214" rx="34" ry="62"/>
        <ellipse className="organ" fill="#8bc9d1" cx="295" cy="214" rx="34" ry="62"/>
      </Organ>
      <Organ id="heart" {...shared}>
        <path className="organ" fill="#d96772" d="M260 268 C220 238 225 200 260 220 C295 200 300 238 260 268Z"/>
      </Organ>
      <Organ id="liver" {...shared}>
        <path className="organ" fill="#a96f55" d="M205 290 Q270 270 310 300 Q275 335 205 320Z"/>
      </Organ>
      <Organ id="stomach_intestines" {...shared}>
        <path className="organ" fill="#e6a5a1" d="M245 315 Q310 315 290 390 Q250 410 225 365Z"/>
      </Organ>
      <Organ id="pancreas" {...shared}>
        <ellipse className="organ" fill="#e4cf73" cx="270" cy="325" rx="42" ry="10"/>
      </Organ>
      <Organ id="kidneys" {...shared}>
        <ellipse className="organ" fill="#9b6b73" cx="215" cy="345" rx="17" ry="29"/>
        <ellipse className="organ" fill="#9b6b73" cx="305" cy="345" rx="17" ry="29"/>
      </Organ>
      <Organ id="reproductive_organs" {...shared}>
        <ellipse className="organ" fill="#c899c5" cx="260" cy="425" rx="32" ry="25"/>
      </Organ>
      <Organ id="lymph_nodes" {...shared} fill="#71b89c">
        <circle className="organ" cx="195" cy="170" r="8"/>
        <circle className="organ" cx="325" cy="170" r="8"/>
        <circle className="organ" cx="205" cy="405" r="8"/>
        <circle className="organ" cx="315" cy="405" r="8"/>
      </Organ>
      <Organ id="bones" {...shared}>
        <path className="organ" fill="none" stroke="#f4efe2" strokeWidth="10" d="M260 155V410M205 175L155 360M315 175L365 360M245 420L225 675M275 420L295 675"/>
      </Organ>
      <Organ id="muscles" {...shared}>
        <path className="organ" fill="none" stroke="#d98c7d" strokeWidth="13" d="M190 180L150 350M330 180L370 350M225 455L210 650M295 455L310 650"/>
      </Organ>
      <Organ id="skin" {...shared}>
        <path className="organ" fill="none" stroke="#efc7ab" strokeWidth="7" d="M195 145Q260 120 325 145L345 390 315 700M175 390L205 700"/>
      </Organ>
    </svg>
  );
}

const column = (name: string, label: string, kind?: string): Column => ({ name, label, kind });
const COLUMNS = [
  column("date", "Date", "timestamp"),
  column("name", "Record"),
  column("value", "Value"),
  column("unit", "Unit"),
  column("flag", "Source flag"),
  column("flagged", "Flag history"),
  column("reference_range", "Reference range"),
  column("note", "Details", "textarea"),
];
const GROUPS: [string, string[]][] = [
  ["Labs", ["lab_results"]],
  ["Medications", ["medications"]],
  ["Notes", ["health_entries", "appointments"]],
  ["Wearables", ["wearable_records"]],
];
const FLAGGED_WORDS = { historical: "Flagged earlier", current: "Flagged in the latest result" };

/** The API's records in the shape the charts read. */
function chartRecords(records: BodyRecord[]): Records {
  const of = (table: string) => records.filter((record) => record.source_table === table);
  return {
    lab_results: of("lab_results").map((r) => ({ id: r.record_id, test_name: r.name, lab_date: r.date, numeric_value: r.numeric_value, unit: r.unit, flag: r.flag })),
    wearable_records: of("wearable_records").map((r) => ({ id: r.record_id, metric_type: r.name, timestamp: r.date, value: r.numeric_value, unit: r.unit })),
    health_entries: of("health_entries").map((r) => ({ id: r.record_id, title: r.name, entry_date: r.date, severity: r.value, note: r.note })),
  };
}

function Area({ personId, part }: { personId: number; part: Part }) {
  const area = useLoad(
    () => send(api.GET("/api/people/{person_id}/body-map/{part}", { params: { path: { person_id: personId, part: part.id as PartId } } })),
    [personId, part.id],
  );
  return (
    <>
      <h2>{part.name}</h2>
      <p className="quiet">{part.systems.join(", ")}</p>
      <Load from={area} what={`Records for ${part.name}`}>
        {({ status, reason, latest_date, records }) => {
          const charts = chartRecords(records);
          const entries = charts.health_entries!;
          const severity = severityPoints(entries);
          const offScale = uncharted(entries);
          const known = GROUPS.flatMap(([, tables]) => tables);
          const other = [...new Set(records.map((r) => r.source_table).filter((table) => !known.includes(table)))];
          return (
            <>
              <section>
                <h3>{status}</h3>
                <p>{reason}</p>
                {records.length === 0 ? (
                  <p className="empty">No records found for this body area in this profile.</p>
                ) : (
                  <dl className="counts">
                    {[
                      ["Relevant records", records.length],
                      ["Current flagged", records.filter((r) => r.flagged === "current").length],
                      ["Flagged earlier", records.filter((r) => r.flagged === "historical").length],
                      ["Latest date", latest_date ? formatDate(latest_date) : "None"],
                    ].map(([label, value]) => (
                      <div key={label}>
                        <dt>{label}</dt>
                        <dd>{value}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </section>
              {[...GROUPS, ["Other", other] as [string, string[]]].map(([title, tables]) => {
                const found = records.filter((r) => tables.includes(r.source_table));
                if (!found.length) return null;
                const isAnyFlagged = found.some((r) => r.flagged);
                const rows = found.map((r) => ({
                  ...r,
                  id: `${r.source_table}-${r.record_id}`,
                  flagged: isAnyFlagged ? (r.flagged ? FLAGGED_WORDS[r.flagged] : "Not flagged") : null,
                }));
                // Record types share one set of columns, and most use only some of them.
                const used = COLUMNS.filter(({ name }) => rows.some((row) => (row as HealthRecord)[name]));
                return (
                  <section key={title}>
                    <h3>{title}</h3>
                    <Table columns={used} rows={rows} />
                  </section>
                );
              })}
              <section>
                <RecordTrend points={trendPoints(charts)} label="Trend record" />
                <MissingNumbers table="lab_results" count={missingNumbers("lab_results", charts.lab_results!)} />
                <Undated count={undatedCount({ lab_results: charts.lab_results!, wearable_records: charts.wearable_records! })} />
              </section>
              {(severity.length > 0 || offScale > 0) && (
                <section>
                  <h3>Symptom severity</h3>
                  <SeverityChart entries={severity} />
                  {offScale > 0 && <p className="quiet">{`Not charted: ${offScale} with a severity but no readable date or no whole number from 1 to 10.`}</p>}
                </section>
              )}
            </>
          );
        }}
      </Load>
    </>
  );
}
