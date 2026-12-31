import { useCallback, useState } from "react";
import { api, saveFile, send, type Person } from "../api/client";
import { Icon } from "../icons";
import { Period, Report, useDateRange } from "../Report";
import { Load, PageTitle, Pick, useLoad } from "../ui";
import "./app-pages.css";

function Document({ load, file }: { load: () => Promise<string>; file: string }) {
  const text = useLoad(load);
  return (
    <Load from={text} what="Records">
      {(markdown) => (
        <div className="document paper">
          <div className="toolbar no-print">
            <button className="primary" onClick={() => window.print()}>
              <Icon name="print" />
              Print
            </button>
            <button onClick={() => saveFile(file, new Blob([markdown], { type: "text/markdown" }))}>Download</button>
          </div>
          <Report>{markdown}</Report>
        </div>
      )}
    </Load>
  );
}

const PARTS = [
  ["labs", "Lab results"],
  ["timeline", "Health timeline"],
  ["wearables", "Home readings"],
] as const;

export function ProviderSummary({ person }: { person: Person }) {
  const range = useDateRange();
  const [include, setInclude] = useState({ labs: true, timeline: true, wearables: true });
  const { start, end } = range;
  const load = useCallback(
    () =>
      send(
        api.GET("/api/people/{person_id}/provider-summary", {
          params: { path: { person_id: person.id }, query: { ...(start && { start }), ...(end && { end }), ...include } },
          parseAs: "text",
        }),
      ),
    [person.id, start, end, include],
  );
  return (
    <>
      <PageTitle title="Provider summary">A written summary of these records to bring to a visit.</PageTitle>
      <div className="toolbar no-print">
        <Period range={range} />
        <fieldset className="picks">
          <legend className="hidden">What to include</legend>
          {PARTS.map(([name, label]) => (
            <Pick key={name} checked={include[name]} onChange={(isOn) => setInclude({ ...include, [name]: isOn })}>
              {label}
            </Pick>
          ))}
        </fieldset>
      </div>
      <section>
        {range.ready ? (
          <Document file="provider_summary.md" load={load} />
        ) : (
          <p className="quiet">Finish the dates to see the summary.</p>
        )}
      </section>
    </>
  );
}

export function EmergencySnapshot({ person }: { person: Person }) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/emergency-snapshot", { params: { path: { person_id: person.id } }, parseAs: "text" })), [person.id]);
  return (
    <>
      <PageTitle title="Emergency snapshot">Key records on one page. In an emergency, call your local emergency number.</PageTitle>
      <Document file="emergency_snapshot.md" load={load} />
    </>
  );
}
