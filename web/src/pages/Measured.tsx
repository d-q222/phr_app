import { useCallback, type ReactNode } from "react";
import { api, send, type HealthRecord, type Person } from "../api/client";
import { Measures } from "../body/Measures";
import { TrendPicker } from "../charts/Charts";
import { countOf } from "../format";
import { useApp } from "../people";
import { Fold, Load, Table, useLoad, type Column } from "../ui";
import { RecordPage } from "./RecordPage";

function Measured({ person, table, intro, overview, renderExtras, onChange }: { person: Person; table: string; intro: string; overview?: ReactNode; renderExtras: (rows: HealthRecord[]) => ReactNode; onChange?: () => void }) {
  const { recordTypes } = useApp();
  const type = recordTypes.find((item) => item.table === table);
  if (!type) return null;
  return <RecordPage personId={person.id} type={type} intro={intro} overview={overview} onChange={onChange} renderExtras={renderExtras} />;
}

export function Labs({ person }: { person: Person }) {
  return <Measured person={person} table="lab_results" intro="Results as the lab wrote them, with any flag the lab gave." renderExtras={(rows) => <TrendPicker table="lab_results" rows={rows} />} />;
}

const SUMMARY: Column[] = [
  { name: "metric_type", label: "Reading" },
  { name: "latest", label: "Latest" },
  { name: "latest_timestamp", label: "Date", kind: "timestamp" },
  { name: "average", label: "Average", kind: "number" },
  { name: "range", label: "Lowest to highest" },
  { name: "count", label: "Readings", kind: "number" },
];

const chartOf = (rows: HealthRecord[]) => (
  <Fold title="Chart the readings shown here">
    <TrendPicker table="wearable_records" rows={rows} />
  </Fold>
);

export function Wearables({ person }: { person: Person }) {
  const load = useCallback(async () => {
    const params = { params: { path: { person_id: person.id } } };
    const [kinds, measures] = await Promise.all([send(api.GET("/api/people/{person_id}/reading-summary", params)), send(api.GET("/api/people/{person_id}/measures", params))]);
    return { kinds, readings: measures.filter((measure) => measure.kind === "reading").toSorted((a, b) => b.date.localeCompare(a.date)) };
  }, [person.id]);
  const summary = useLoad(load);
  const overview = (
    <Load from={summary} what="The overview of these readings">
      {({ kinds, readings }) => (
        <>
          <section className="readings" aria-label="Each reading over time">
            <Measures person={person} measures={readings} />
          </section>
          {kinds.length > 0 && (
            <Fold title="Average and range of each reading">
              <Table
                columns={SUMMARY}
                rows={kinds
                  .toSorted((a, b) => a.metric_type.localeCompare(b.metric_type))
                  .map(({ metric_type, latest, unit, latest_timestamp, average, minimum, maximum, count }) => ({
                    metric_type,
                    latest: `${latest} ${unit ?? ""}`.trim(),
                    latest_timestamp,
                    average,
                    range: `${minimum} to ${maximum}`,
                    count,
                  }))}
              />
              {kinds
                .filter((kind) => kind.left_out > 0)
                .map((kind) => (
                  <p key={kind.metric_type} className="quiet">
                    {kind.metric_type}: {countOf(kind.left_out, "reading with a different or missing unit is", "readings with a different or missing unit are")} left out.
                  </p>
                ))}
            </Fold>
          )}
          <h2 className="every">Every reading</h2>
        </>
      )}
    </Load>
  );
  return <Measured person={person} table="wearable_records" intro="Readings from devices and home measurements." overview={overview} onChange={summary.reload} renderExtras={chartOf} />;
}
