import { useState } from "react";
import { api, send, type Person } from "../api/client";
import { DateRange, Report, useDateRange } from "../Report";
import { Load, PageTitle, useLoad } from "../ui";
import "./app-pages.css";

function download(name: string, text: string) {
  const address = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  const link = document.createElement("a");
  link.href = address;
  link.download = name;
  link.click();
  URL.revokeObjectURL(address);
}

function Document({ load, dependencies, file }: { load: () => Promise<string>; dependencies: unknown[]; file: string }) {
  const text = useLoad(load, dependencies);
  return (
    <Load from={text} what="Records">
      {(markdown) => (
        <div className="document">
          <div className="toolbar no-print">
            <button onClick={() => window.print()}>Print</button>
            <button onClick={() => download(file, markdown)}>Download</button>
          </div>
          <Report>{markdown}</Report>
        </div>
      )}
    </Load>
  );
}

const PARTS = [
  ["labs", "Include labs"],
  ["timeline", "Include health timeline"],
  ["wearables", "Include wearables"],
] as const;

export function ProviderSummary({ person }: { person: Person }) {
  const range = useDateRange();
  const [include, setInclude] = useState({ labs: true, timeline: true, wearables: true });
  const { start, end } = range;
  return (
    <>
      <PageTitle title="Provider summary">A written summary of these records to bring to a visit.</PageTitle>
      <div className="no-print">
        <DateRange range={range} />
        <fieldset className="checks">
          <legend>What to include</legend>
          {PARTS.map(([name, label]) => (
            <label key={name} className="check">
              <input type="checkbox" checked={include[name]} onChange={(event) => setInclude({ ...include, [name]: event.target.checked })} />
              {label}
            </label>
          ))}
        </fieldset>
      </div>
      <section>
        {range.ready ? (
          <Document
            file="provider_summary.md"
            dependencies={[person.id, start, end, include.labs, include.timeline, include.wearables]}
            load={() =>
              send(
                api.GET("/api/people/{person_id}/provider-summary", {
                  params: { path: { person_id: person.id }, query: { ...(start && { start }), ...(end && { end }), ...include } },
                  parseAs: "text",
                }),
              )
            }
          />
        ) : (
          <p className="quiet">Finish the dates to see the summary.</p>
        )}
      </section>
    </>
  );
}

export function EmergencySnapshot({ person }: { person: Person }) {
  return (
    <>
      <PageTitle title="Emergency snapshot">Key records on one page. In an emergency, call your local emergency number.</PageTitle>
      <Document
        file="emergency_snapshot.md"
        dependencies={[person.id]}
        load={() => send(api.GET("/api/people/{person_id}/emergency-snapshot", { params: { path: { person_id: person.id } }, parseAs: "text" }))}
      />
    </>
  );
}
