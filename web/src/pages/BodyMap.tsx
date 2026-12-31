import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, send, type HealthRecord, type Person, type Schemas } from "../api/client";
import { MissingNumbers, RecordTrend, SeverityChart, Undated } from "../charts/Charts";
import { missingNumbers, severityPoints, trendPoints, uncharted, undatedCount } from "../charts/data";
import { countOf, dayInWords, formatDate } from "../format";
import { Icon } from "../icons";
import { Load, PageTitle, Table, useLoad, type Column } from "../ui";

type Part = Schemas["BodyPart"];
type BodyRecord = Schemas["BodyRecord"];
type PartId = Part["id"];

export function BodyMap({ person }: { person: Person }) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/body-map", { params: { path: { person_id: person.id } } })), [person.id]);
  const parts = useLoad(load);
  const [selected, setSelected] = useState<PartId | null>(null);
  const [last, setLast] = useState<PartId | null>(null);
  const select = (id: PartId | null) => (setLast(selected), setSelected(id));
  return (
    <>
      <PageTitle title="Body map">Records grouped by the part of the body they are commonly kept for.</PageTitle>
      <Load from={parts} what="Body areas">
        {(all) => {
          const part = all.find((item) => item.id === selected);
          return (
            <div className={part ? "body-map has-part" : "body-map"}>
              <div>
                <Figure parts={all} selected={selected} onSelect={select} />
                <p className="body-key small">
                  <span className="key-has">Has records</span>
                  <span className="key-none">Nothing recorded</span>
                  {all.some((item) => item.flagged === "now") && <span className="key-flag">Flagged by the lab now</span>}
                </p>
              </div>
              {part ? (
                <Shown key={part.id}>
                  <button className="back link" onClick={() => select(null)}>
                    <Icon name="back" />
                    All body parts
                  </button>
                  <Area personId={person.id} part={part} />
                </Shown>
              ) : (
                <Overview parts={all} last={last} onSelect={select} />
              )}
            </div>
          );
        }}
      </Load>
    </>
  );
}

function Shown({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    if (document.activeElement === document.body) element.querySelector("button")?.focus({ preventScroll: true });
    const { top } = element.getBoundingClientRect();
    if (top < 0 || top > window.innerHeight * 0.6) element.scrollIntoView();
  }, []);
  return <div ref={box}>{children}</div>;
}

const FLAGGED = { now: "Flagged by the lab now", earlier: "Flagged earlier" };
const ORDER = ["now", "earlier", null];
const takeLostFocus = (element: HTMLElement | null) => void (document.activeElement === document.body && element?.focus());

function Overview({ parts, last, onSelect }: { parts: Part[]; last: PartId | null; onSelect: (id: PartId) => void }) {
  const kept = parts.filter((part) => part.records > 0).toSorted((a, b) => ORDER.indexOf(a.flagged) - ORDER.indexOf(b.flagged) || b.records - a.records);
  const empty = parts.filter((part) => part.records === 0);
  return (
    <div>
      <h2>{kept.length ? "Where the records are" : "No records point to a part of the body yet"}</h2>
      <ul className="body-parts">
        {kept.map((part) => (
          <li key={part.id}>
            <button ref={part.id === last ? takeLostFocus : undefined} onClick={() => onSelect(part.id)}>
              <strong>{part.name}</strong>
              <span>
                {countOf(part.records, "record")}
                {part.latest_date && `, newest ${dayInWords(part.latest_date)}`}
              </span>
              {part.flagged && <em className={`is-${part.flagged}`}>{FLAGGED[part.flagged]}</em>}
              <Icon name="forward" />
            </button>
          </li>
        ))}
      </ul>
      {empty.length > 0 && <p className="quiet">Nothing recorded for: {empty.map((part) => part.name).join(", ")}.</p>}
    </div>
  );
}

type Choice = { parts: Part[]; selected: PartId | null; onSelect: (id: PartId) => void };

const MARKS: Record<PartId, [number, number]> = {
  brain: [175, 28],
  thyroid: [165, 96],
  lungs: [109, 160],
  heart: [173, 178],
  liver: [108, 230],
  pancreas: [176, 262],
  kidneys: [111, 262],
  stomach_intestines: [172, 300],
  reproductive_organs: [164, 340],
  lymph_nodes: [203, 180],
  bones: [57, 320],
  muscles: [200, 370],
  skin: [250, 300],
  general_body: [150, 400],
};

function Organ({ id, parts, selected, onSelect, children }: Choice & { id: PartId; children: ReactNode }) {
  const part = parts.find((item) => item.id === id);
  if (!part) return null;
  const label = [part.name, part.records ? countOf(part.records, "record") : "nothing recorded", part.flagged && FLAGGED[part.flagged].toLowerCase()].filter(Boolean).join(", ");
  return (
    <g
      id={id}
      className={part.records ? "has-records" : undefined}
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={selected === id}
      onClick={() => onSelect(id)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        onSelect(id);
      }}
    >
      <title>{label}</title>
      {children}
    </g>
  );
}

const BODY = "M 163 84 C 162 96 162 104 166 109 C 174 117 194 117 208 125 C 222 132 228 148 230 168 C 233 196 238 222 243 250 C 247 280 252 306 256 332 C 263 344 263 364 257 376 C 253 383 247 379 245 368 C 243 352 241 344 238 336 C 230 306 224 280 220 250 C 216 226 212 204 208 182 C 206 206 201 230 200 254 C 199 280 206 300 210 326 C 213 370 207 420 203 466 C 202 486 205 500 203 524 C 200 566 191 600 188 640 C 189 654 199 662 201 670 C 202 677 197 679 188 679 C 182 679 176 679 170 679 C 165 678 165 672 166 664 C 167 640 162 590 163 540 C 164 510 165 490 163 466 C 161 420 156 380 150 354 C 144 380 139 420 137 466 C 135 490 136 510 137 540 C 138 590 133 640 134 664 C 135 672 135 678 130 679 C 124 679 118 679 112 679 C 103 679 98 677 99 670 C 101 662 111 654 112 640 C 109 600 100 566 97 524 C 95 500 98 486 97 466 C 93 420 87 370 90 326 C 94 300 101 280 100 254 C 99 230 94 206 92 182 C 88 204 84 226 80 250 C 76 280 70 306 62 336 C 59 344 57 352 55 368 C 53 379 47 383 43 376 C 37 364 37 344 44 332 C 48 306 53 280 57 250 C 62 222 67 196 70 168 C 72 148 78 132 92 125 C 106 117 126 117 134 109 C 138 104 138 96 137 84 C 128 78 119 62 119 46 C 119 24 132 12 150 12 C 168 12 181 24 181 46 C 181 62 172 78 163 84 Z";
const LUNG = "M 158 142 C 172 128 188 142 194 172 C 199 196 198 212 192 216 C 180 214 166 209 159 204 C 157 184 157 160 158 142 Z";
const LUNG_OPPOSITE = "M 142 142 C 128 128 112 142 106 172 C 101 196 102 212 108 216 C 120 214 134 209 141 204 C 143 184 143 160 142 142 Z";

function Figure(shared: Choice) {
  return (
    <svg className="body-figure" viewBox="30 2 240 690" role="group" aria-label="Front view body map">
      <Organ id="general_body" {...shared}>
        <path className="body" d={BODY} />
      </Organ>
      <Organ id="skin" {...shared}>
        <path className="line skin" d={BODY} />
      </Organ>
      <Organ id="bones" {...shared}>
        <path className="line bone" d="M 85 142 C 81 172 79 206 75 244 M 71 256 C 66 280 61 306 56 328 M 118 344 C 114 384 112 424 114 466 M 116 482 C 116 540 122 600 124 652" />
        <path className="line spine" d="M 150 112 V 330" />
      </Organ>
      <Organ id="muscles" {...shared}>
        <path className="organ" d="M 215 144 C 224 152 227 178 230 204 C 232 220 231 232 228 238 C 221 224 216 198 213 174 C 212 162 212 152 215 144 Z M 164 372 C 176 356 196 352 203 362 C 204 398 200 430 194 462 C 186 470 176 470 171 462 C 168 430 165 400 164 372 Z M 171 490 C 178 484 190 484 196 494 C 200 524 194 556 187 586 C 182 590 177 588 174 582 C 171 550 169 518 171 490 Z" />
      </Organ>
      <Organ id="brain" {...shared}>
        <path className="organ" d="M 150 24 C 140 17 126 24 127 38 C 122 48 132 58 142 55 C 146 58 154 58 158 55 C 168 58 178 48 173 38 C 174 24 160 17 150 24 Z" />
        <path className="fold" d="M 150 25 V 55 M 138 32 C 143 34 143 40 138 43 M 162 32 C 157 34 157 40 162 43" />
      </Organ>
      <Organ id="thyroid" {...shared}>
        <path className="organ" d="M 150 104 C 146 96 140 93 138 98 C 137 107 142 114 147 112 C 149 111 151 111 153 112 C 158 114 163 107 162 98 C 160 93 154 96 150 104 Z" />
      </Organ>
      <Organ id="lungs" {...shared}>
        <path className="organ" d={LUNG} />
        <path className="organ" d={LUNG_OPPOSITE} />
      </Organ>
      <Organ id="heart" {...shared}>
        <path className="organ" d="M 153 210 C 138 198 134 184 142 177 C 148 173 153 177 155 182 C 159 175 168 173 173 180 C 178 190 168 203 153 210 Z" />
      </Organ>
      <Organ id="kidneys" {...shared}>
        <path className="organ" d="M 114 256 C 104 254 102 286 112 288 C 120 288 121 280 117 273 C 120 266 121 257 114 256 Z M 186 256 C 196 254 198 286 188 288 C 180 288 179 280 183 273 C 180 266 179 257 186 256 Z" />
      </Organ>
      <Organ id="stomach_intestines" {...shared}>
        <path className="organ" d="M 172 222 C 188 218 199 230 194 242 C 189 253 172 254 163 248 C 171 243 171 232 172 222 Z" />
        <path className="organ" d="M 130 278 C 140 272 160 272 170 278 C 180 288 180 314 168 322 C 158 328 142 328 132 322 C 120 314 120 288 130 278 Z" />
        <path className="fold" d="M 132 288 H 164 C 172 288 172 299 164 299 H 136 C 128 299 128 310 136 310 H 166" />
      </Organ>
      <Organ id="liver" {...shared}>
        <path className="organ" d="M 104 240 C 106 222 136 217 168 223 C 166 236 148 242 134 249 C 118 257 104 254 104 240 Z" />
      </Organ>
      <Organ id="pancreas" {...shared}>
        <path className="organ" d="M 128 264 C 128 257 138 257 144 260 C 154 262 164 256 174 258 C 177 263 166 269 152 270 C 140 271 129 271 128 264 Z" />
      </Organ>
      <Organ id="reproductive_organs" {...shared}>
        <path className="organ" d="M 136 340 C 142 335 158 335 164 340 C 164 350 157 358 150 358 C 143 358 136 350 136 340 Z" />
      </Organ>
      <Organ id="lymph_nodes" {...shared}>
        {[[130, 124], [170, 124], [97, 184], [203, 184], [108, 340], [192, 340]].map(([x, y]) => (
          <circle key={`${x} ${y}`} className="organ" cx={x} cy={y} r="6" />
        ))}
      </Organ>
      {shared.parts
        .filter((part) => part.flagged === "now")
        .map(({ id }) => (
          <circle key={id} className="flag-mark" cx={MARKS[id][0]} cy={MARKS[id][1]} r="7" />
        ))}
    </svg>
  );
}

const column = (name: string, label: string, kind?: string): Column => ({ name, label, kind });
const COLUMNS = [
  column("date", "Date", "timestamp"),
  column("name", "Record"),
  column("value", "Value"),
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

function chartRecords(records: BodyRecord[]): Record<"lab_results" | "wearable_records" | "health_entries", HealthRecord[]> {
  const of = (table: string) => records.filter((record) => record.source_table === table);
  return {
    lab_results: of("lab_results").map((r) => ({ id: r.record_id, test_name: r.name, lab_date: r.date, numeric_value: r.numeric_value, unit: r.unit, flag: r.flag })),
    wearable_records: of("wearable_records").map((r) => ({ id: r.record_id, metric_type: r.name, timestamp: r.date, value: r.numeric_value, unit: r.unit })),
    health_entries: of("health_entries").map((r) => ({ id: r.record_id, title: r.name, entry_date: r.date, severity: r.value, note: r.note })),
  };
}

function Area({ personId, part }: { personId: number; part: Part }) {
  const load = useCallback(
    () => send(api.GET("/api/people/{person_id}/body-map/{part}", { params: { path: { person_id: personId, part: part.id } } })),
    [personId, part.id],
  );
  const area = useLoad(load);
  return (
    <>
      <h2>{part.name}</h2>
      <p className="quiet">{part.systems.join(", ")}</p>
      <Load from={area} what={`Records for ${part.name}`}>
        {({ status, reason, latest_date, records }) => {
          const charts = chartRecords(records);
          const entries = charts.health_entries;
          const severity = severityPoints(entries);
          const offScale = uncharted(entries);
          const known = new Set(GROUPS.flatMap(([, tables]) => tables));
          const other = [...new Set(records.map((r) => r.source_table).filter((table) => !known.has(table)))];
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
                      ["Records", records.length],
                      ["Flagged now", records.filter((r) => r.flagged === "current").length],
                      ["Flagged earlier", records.filter((r) => r.flagged === "historical").length],
                      ["Newest", latest_date ? formatDate(latest_date) : "None"],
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
                const rows = found.map((r) =>
                  Object.assign({}, r, {
                    id: `${r.source_table}-${r.record_id}`,
                    value: r.value === null || r.value === "" ? null : [r.value, r.unit].filter(Boolean).join(" "),
                    flagged: isAnyFlagged ? (r.flagged ? FLAGGED_WORDS[r.flagged] : "Not flagged") : null,
                  }),
                );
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
                <MissingNumbers table="lab_results" count={missingNumbers("lab_results", charts.lab_results)} />
                <Undated count={undatedCount({ lab_results: charts.lab_results, wearable_records: charts.wearable_records })} />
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
