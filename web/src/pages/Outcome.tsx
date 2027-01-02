import type { Schemas } from "../api/client";
import { formatDate, keyed } from "../format";
import { Notice } from "../ui";

export type Result = Schemas["Imported"] & Partial<Schemas["HealthRecordImported"] & Schemas["AppleHealthImported"]>;

export function Outcome({ result }: { result: Result }) {
  const { patient, already_there: alreadyThere = 0, first_day: first, last_day: last } = result;
  const counts = result.counts && Object.entries(result.counts);
  const nothing = counts !== null && counts !== undefined && counts.every(([, count]) => count === 0);
  return (
    <Notice tone={nothing && !alreadyThere ? "problem" : "good"}>
      {patient && <p>{`The file is for ${patient}.`}</p>}
      <p>{nothing ? (alreadyThere ? "Everything this app can read in the file is already here." : "Nothing was imported.") : counts ? "Import finished." : "Backup restored."}</p>
      {!nothing && counts && (
        <ul>
          {counts.filter(([, count]) => count > 0).map(([name, count]) => (
            <li key={name}>
              {name.replaceAll("_", " ")}: {count}
            </li>
          ))}
        </ul>
      )}
      {!nothing && first && last && <p>{`Readings from ${formatDate(first)} to ${formatDate(last)}.`}</p>}
      {!nothing && alreadyThere > 0 && <p>{`Already here, so not added again: ${alreadyThere}`}</p>}
      {result.skipped.length > 0 && (
        <>
          <p>Skipped: {result.skipped.length}</p>
          <ul>
            {keyed(result.skipped, String).map(([key, reason]) => (
              <li key={key}>{reason}</li>
            ))}
          </ul>
        </>
      )}
    </Notice>
  );
}
