import { useCallback, useState } from "react";
import { api, send, type HealthRecord, type Person, type Schemas } from "../api/client";
import { FLAG_CAPTION, FlagStrip, MedicationTimeline, MissingNumbers, MonthlyCounts, RangeBands, SeverityChart, Sparkline, TrendChart, Undated } from "../charts/Charts";
import {
  bySeries,
  firstLatest,
  flagHistory,
  headlinePoints,
  normalName,
  latestDay,
  medicationSpans,
  missingNumbers,
  monthlyCounts,
  rangePeriod,
  seriesWithRange,
  severityPoints,
  TABLE_LABELS,
  timeDomain,
  trendPoints,
  uncharted,
  undatedCount,
  valueRanges,
  type Point,
  type Series,
} from "../charts/data";
import { countOf, formatDate, isFlagged, today } from "../format";
import { useApp } from "../people";
import { hrefFor, useRoute } from "../route";
import { Fold, Load, PageTitle, Notice, Pick, Table, useLoad, type Column } from "../ui";
import { RecordPage } from "./RecordPage";

type Condition = Schemas["ConditionRecords"];

const column = (name: string, label: string, kind?: string): Column => ({ name, label, kind });
const COLUMNS: Record<string, Column[]> = {
  lab_results: [column("lab_date", "Date", "date"), column("test_name", "Record"), column("result_value", "Value"), column("unit", "Unit"), column("flag", "Flag"), column("notes", "Notes")],
  medications: [column("start_date", "Date", "date"), column("name", "Record"), column("dose", "Dose"), column("frequency", "Frequency"), column("status", "Status"), column("reason", "Reason")],
  wearable_records: [column("timestamp", "Date", "timestamp"), column("metric_type", "Record"), column("value", "Value"), column("unit", "Unit"), column("source", "Source")],
  health_entries: [column("entry_date", "Date", "date"), column("title", "Record"), column("severity", "Severity"), column("note", "Note")],
};

function useConditions(person: Person) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/condition-records", { params: { path: { person_id: person.id } } })), [person.id]);
  return useLoad(load);
}

export function ConditionsGlance({ person }: { person: Person }) {
  const conditions = useConditions(person);
  return (
    <section aria-label="Conditions">
      <h2>Conditions</h2>
      <Load from={conditions} what="Conditions">
        {(all) =>
          all.length === 0 ? (
            <p>
              No conditions are written down. <a href={hrefFor(person.id, "conditions")}>Add one a doctor has named</a> to see its records together.
            </p>
          ) : (
            <ul className="condition-glance">
              {all.map((condition) => (
                <ConditionCard key={condition.name} person={person} condition={condition} />
              ))}
            </ul>
          )
        }
      </Load>
    </section>
  );
}

function ConditionCard({ person, condition }: { person: Person; condition: Condition }) {
  const { name, source, records } = condition;
  const total = Object.values(records).reduce((sum, rows) => sum + rows.length, 0);
  const series = bySeries(headlinePoints(condition)).toSorted((a, b) => (b.at(-1)?.time ?? 0) - (a.at(-1)?.time ?? 0))[0];
  return (
    <li>
      <h3>
        <a href={hrefFor(person.id, "conditions", name)}>{name}</a>
      </h3>
      <p className="quiet small">{[source && `Named by: ${source}`, total ? countOf(total, "linked record") : "No linked records yet"].filter(Boolean).join(". ")}.</p>
      {series && <Sparkline title={name} points={series} />}
    </li>
  );
}

export function Conditions({ person }: { person: Person }) {
  const { recordTypes } = useApp();
  const { detail } = useRoute();
  const conditions = useConditions(person);
  const type = recordTypes.find((item) => item.table === "conditions");
  if (!type) return null;
  return (
    <>
      <PageTitle title={type.title}>Conditions someone has told this family member about, and the records commonly kept for them.</PageTitle>
      <Load from={conditions} what="Records for tracked conditions">
        {(all) => <Overview key={detail} all={all} start={detail} />}
      </Load>
      <div className="conditions-records">
        <RecordPage personId={person.id} type={type} isPart onChange={conditions.reload} />
      </div>
    </>
  );
}

function Overview({ all, start }: { all: Condition[]; start: string }) {
  const [chosen, setChosen] = useState(start);
  const selected = all.find((item) => item.name === chosen) ?? all[0];
  if (!selected) return null;
  return (
    <>
      <fieldset className="picks">
        <legend>Condition</legend>
        {all.map((item) => (
          <Pick key={item.name} name="condition" checked={item === selected} onChange={() => setChosen(item.name)}>
            {item.name}
          </Pick>
        ))}
      </fieldset>
      <Detail key={selected.name} condition={selected} others={all.filter((item) => item !== selected)} />
    </>
  );
}

function Detail({ condition, others }: { condition: Condition; others: Condition[] }) {
  const { records, name, mapped, headline_record } = condition;
  if (!mapped)
    return (
      <section>
        <h2>{name}</h2>
        <Notice>This app knows no records commonly kept for this condition.</Notice>
      </section>
    );
  const total = Object.values(records).reduce((sum, rows) => sum + rows.length, 0);
  const points = trendPoints(records);
  const marks = flagHistory(records);
  const counts = monthlyCounts(records);
  const entries = records.health_entries ?? [];
  const severity = severityPoints(entries);
  const offScale = uncharted(entries);
  const latest = latestDay(records);
  return (
    <>
      <section>
        <h2>{name}</h2>
        {total === 0 ? (
          <p className="empty">None of the records commonly kept for this condition are recorded yet.</p>
        ) : (
          <>
            <dl className="counts">
              <Count label="Linked records" value={total} />
              <Count label="Source-flagged results" value={(records.lab_results ?? []).filter((row) => isFlagged(row.flag)).length} />
              <Count label="Medications recorded" value={records.medications?.length ?? 0} />
              <Count label="Most recent record" value={latest ? formatDate(latest) : "No readable date"} />
            </dl>
            <Undated count={undatedCount(records)} />
          </>
        )}
        <MissingNumbers table="lab_results" count={missingNumbers("lab_results", records.lab_results ?? [])} />
        <MissingNumbers table="wearable_records" count={missingNumbers("wearable_records", records.wearable_records ?? [])} />
      </section>
      {points.length > 0 && <Trends points={points} medications={records.medications ?? []} first={headline_record} />}
      {(severity.length > 0 || offScale > 0) && (
        <section>
          <h2>Recorded symptom severity</h2>
          <SeverityChart entries={severity} />
          {offScale > 0 && <p className="quiet">{`Not charted: ${offScale} with a severity but no readable date or no whole number from 1 to 10.`}</p>}
        </section>
      )}
      {points.length > 0 && <Changes points={points} />}
      {marks.length > 0 && (
        <Fold title="Source-flag history">
          <FlagStrip marks={marks} />
          <p className="quiet">One mark per record. Only lab results carry a source flag, so records of other types are drawn hollow. That is an absence, not a status this app assigned.</p>
        </Fold>
      )}
      {counts.length > 0 && (
        <Fold title="How often recorded">
          <MonthlyCounts counts={counts} />
          <p className="quiet">How many linked records exist each month. It does not evaluate whether that was often enough.</p>
        </Fold>
      )}
      <Variability points={points} />
      <Others conditions={others} />
      {total > 0 && <Linked records={records} />}
    </>
  );
}

function Count({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function Trends({ points, medications, first }: { points: Point[]; medications: HealthRecord[]; first?: string | null }) {
  const names = [...new Set(points.map((point) => point.record))].toSorted();
  const [chosen, setChosen] = useState([names.find((name) => normalName(name) === normalName(first)) ?? names[0]]);
  const shown = points.filter((point) => chosen.includes(point.record));
  const spans = medicationSpans(medications, today());
  const domain = timeDomain([...shown.map((point) => point.time), ...spans.flatMap((span) => [span.start, span.end])]);
  const undatedStarts = medications.length - spans.length;
  return (
    <section>
      <h2>Measurement trends</h2>
      <fieldset className="picks">
        <legend>Show on the chart</legend>
        {names.map((name) => (
          <Pick key={name} checked={chosen.includes(name)} onChange={(isOn) => setChosen(isOn ? [...chosen, name] : chosen.filter((item) => item !== name))}>
            {name}
          </Pick>
        ))}
      </fieldset>
      {shown.length === 0 ? (
        <p className="quiet">Pick at least one to chart.</p>
      ) : (
        <>
          {bySeries(shown).map((series) => (
            <TrendChart key={`${series[0].record} ${series[0].unit}`} points={series} domain={domain} />
          ))}
          <MedicationTimeline spans={spans} domain={domain} />
          {undatedStarts > 0 && <p className="quiet">{`Not on the timeline: ${undatedStarts} medication ${undatedStarts === 1 ? "record" : "records"} with no readable start date.`}</p>}
          <p className="quiet">{FLAG_CAPTION}</p>
          {spans.length > 0 && <p className="quiet">Timing only. Records show when a medication was recorded, not whether it affected any result.</p>}
        </>
      )}
    </section>
  );
}

const signed = (change: number | null) => (change === null ? "Not compared" : change > 0 ? `+${change}` : String(change));

const shownValue = (point: Point, mixed: boolean) => (mixed ? `${point.value} ${point.unit || "(no unit)"}` : point.value);

function Changes({ points }: { points: Point[] }) {
  const summaries = firstLatest(points);
  return (
    <section>
      <h2>First and latest</h2>
      <Table
        columns={[
          column("record", "Record"),
          column("unit", "Unit"),
          column("first", "First"),
          column("firstFlag", "First flag"),
          column("latest", "Latest"),
          column("latestFlag", "Latest flag"),
          column("change", "Change"),
          column("results", "Results", "number"),
        ]}
        rows={summaries.map((item) => ({
          id: item.record,
          record: item.record,
          unit: item.unit,
          first: shownValue(item.first, item.change === null),
          firstFlag: item.first.flag || "Not flagged",
          latest: shownValue(item.latest, item.change === null),
          latestFlag: item.latest.flag || "Not flagged",
          change: signed(item.change),
          results: item.results,
        }))}
      />
      <p className="quiet">Change is the difference between the first and most recent stored values.</p>
    </section>
  );
}

const seriesName = ([{ record, unit }]: Series) => `${record} (${unit || "no unit recorded"})`;

function Variability({ points }: { points: Point[] }) {
  const dense = seriesWithRange(points);
  const [chosen, setChosen] = useState("");
  const series = dense.find((item) => seriesName(item) === chosen) ?? dense[0];
  if (!series) return null;
  const period = rangePeriod(series);
  if (!period) return null;
  const [{ record, unit }] = series;
  return (
    <Fold title="Variability">
      <label className="chart-select">
        Spread of
        <select value={seriesName(series)} onChange={(event) => setChosen(event.target.value)}>
          {dense.map((item) => (
            <option key={seriesName(item)}>{seriesName(item)}</option>
          ))}
        </select>
      </label>
      <RangeBands ranges={valueRanges(series, period)} period={period} record={record} unit={unit} />
      <p className="quiet">{`The shaded band runs from each ${period}'s lowest to highest reading. The line is that ${period}'s mean.`}</p>
    </Fold>
  );
}

function Others({ conditions }: { conditions: Condition[] }) {
  const lines = conditions.flatMap((item) => bySeries(headlinePoints(item)).map((series) => ({ name: item.name, series })));
  if (!lines.length) return null;
  const domain = timeDomain(lines.flatMap((line) => line.series.map((point) => point.time)));
  return (
    <Fold title="Other tracked conditions">
      <div className="sparklines">
        {lines.map((line) => (
          <Sparkline key={`${line.name} ${line.series[0].unit}`} title={line.name} points={line.series} domain={domain} />
        ))}
      </div>
      <p className="quiet">One commonly followed measurement per condition, each on its own scale. A condition appears here only when its records include that measurement.</p>
    </Fold>
  );
}

function Linked({ records }: { records: Condition["records"] }) {
  return (
    <Fold title="Linked records">
      <p className="quiet">Record types commonly tracked for this condition, grouped by type. Listing a record here does not mean it was recorded for this condition.</p>
      {Object.entries(records).flatMap(([table, rows]) => {
        const columns = COLUMNS[table];
        if (!columns || rows.length === 0) return [];
        return [
          <div key={table}>
            <h3>{TABLE_LABELS[table]}</h3>
            <Table columns={columns} rows={table === "lab_results" ? rows.map((row) => ({ ...row, result_value: row.result_value || (row.numeric_value ?? null) })) : rows} />
          </div>,
        ];
      })}
    </Fold>
  );
}
