import { useCallback } from "react";
import { api, send, type HealthRecord, type Person, type Schemas } from "../api/client";
import { Explorer, useBody } from "../body/Explorer";
import { MissingNumbers, RecordTrend, SeverityChart, Undated } from "../charts/Charts";
import { missingNumbers, severityPoints, trendPoints, uncharted, undatedCount } from "../charts/data";
import { formatDate } from "../format";
import { goTo, useRoute } from "../route";
import { Load, PageTitle, Table, useLoad, type Column } from "../ui";
import { useHome } from "./Home";
import { useFolder, type Folder } from "./folder";

type Part = Schemas["BodyPart"];
type BodyRecord = Schemas["BodyRecord"];

export function BodyMap({ person }: { person: Person }) {
  const body = useBody(person);
  const home = useHome(person);
  return (
    <>
      <PageTitle title="Body map">Turn the body, pick a system or a part, and see what is recorded there.</PageTitle>
      <Load from={body} what="Body areas">
        {(data) => (home.data?.folder ? <WithFolder person={person} data={data} folder={home.data.folder} /> : <Map person={person} data={data} />)}
      </Load>
      <p className="body-credit">
        The body is made from BodyParts3D, © The Database Center for Life Science, licensed under CC Attribution 4.0 International, and the 3D Reference Organ for Lung, Male v1.4, by Kristen Browne and Heidi Schlehlein (2024), CC BY 4.0. Shapes were
        joined, simplified and smoothed, and a few small organs were drawn for this app. It is a picture of a body, not of this person.
      </p>
    </>
  );
}

type MapProps = Pick<Parameters<typeof Explorer>[0], "person" | "data" | "folder">;

function WithFolder({ folder, ...rest }: Omit<MapProps, "folder"> & { folder: Folder }) {
  return <Map {...rest} folder={useFolder(rest.person, folder)} />;
}

function Map({ person, data, folder }: MapProps) {
  const { detail } = useRoute();
  const part = data.map.parts.find((item) => item.id === detail);
  return (
    <>
      <Explorer person={person} data={data} folder={folder} selected={part?.id ?? null} onSelect={(id) => goTo(person.id, "body-map", id ?? "")}>
        {null}
      </Explorer>
      {part && (
        <section aria-label={`Records for ${part.name}`}>
          <h2>Everything kept for {part.name.toLowerCase()}</h2>
          <Area personId={person.id} part={part} />
        </section>
      )}
    </>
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
  ["Conditions", ["conditions"]],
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
