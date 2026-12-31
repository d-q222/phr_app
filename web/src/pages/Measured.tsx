import { useCallback, type ReactNode } from "react";
import { api, send, type Person } from "../api/client";
import { TrendPicker } from "../charts/Charts";
import { countOf } from "../format";
import { useApp } from "../people";
import { Load, Table, useLoad, type Column } from "../ui";
import { RecordPage } from "./RecordPage";

function Measured({ person, table, intro, averages, onChange }: { person: Person; table: string; intro: string; averages?: ReactNode; onChange?: () => void }) {
  const { recordTypes } = useApp();
  const type = recordTypes.find((item) => item.table === table);
  if (!type) return null;
  return <RecordPage personId={person.id} type={type} intro={intro} averages={averages} onChange={onChange} renderExtras={(rows) => <TrendPicker table={table} rows={rows} />} />;
}

export function Labs({ person }: { person: Person }) {
  return <Measured person={person} table="lab_results" intro="Results as the lab wrote them, with any flag the lab gave." />;
}

const SUMMARY: Column[] = [
  { name: "metric_type", label: "Reading" },
  { name: "latest", label: "Latest" },
  { name: "latest_timestamp", label: "Date", kind: "timestamp" },
  { name: "average", label: "Average", kind: "number" },
  { name: "range", label: "Lowest to highest" },
  { name: "count", label: "Readings", kind: "number" },
];

export function Wearables({ person }: { person: Person }) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/reading-summary", { params: { path: { person_id: person.id } } })), [person.id]);
  const summary = useLoad(load);
  const averages = (
      <Load from={summary} what="The averages">
        {(kinds) =>
          kinds.length > 0 && (
            <details className="averages">
              <summary>Average and range of each reading</summary>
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
            </details>
          )
        }
      </Load>
  );
  return <Measured person={person} table="wearable_records" intro="Readings from devices and home measurements." averages={averages} onChange={summary.reload} />;
}
