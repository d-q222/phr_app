import type { Person } from "../api/client";
import { TrendPicker } from "../charts/Charts";
import { useApp } from "../people";
import { RecordPage } from "./RecordPage";

function Measured({ person, table, intro }: { person: Person; table: string; intro: string }) {
  const { recordTypes } = useApp();
  const type = recordTypes.find((item) => item.table === table);
  if (!type) return null;
  return <RecordPage personId={person.id} type={type} intro={intro} renderExtras={(rows) => <TrendPicker table={table} rows={rows} />} />;
}

export function Labs({ person }: { person: Person }) {
  return <Measured person={person} table="lab_results" intro="Results as the lab wrote them, with any flag the lab gave." />;
}

export function Wearables({ person }: { person: Person }) {
  return <Measured person={person} table="wearable_records" intro="Readings from devices and home measurements." />;
}
