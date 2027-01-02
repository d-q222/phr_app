import { useState, type ReactNode } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { Flag } from "../flags";
import { countOf, keyed, today } from "../format";
import { useApp } from "../people";
import { Fold, LateFailure, Notice, useIsShown } from "../ui";
import { Outcome, type Result } from "./Outcome";

function Row({ row, chosen, onChange }: { row: Schemas["LabReportRow"]; chosen: boolean; onChange: () => void }) {
  return (
    <li>
      <label className="check">
        <input type="checkbox" checked={chosen} onChange={onChange} />
        <span>
          <strong>{row.test_name}</strong>
          <span className="value">{`${row.result_value}\u00A0${row.unit}`.trim()}</span> <Flag flag={row.flag} />
          {row.range && <span className="quiet">{`Lab’s range: ${row.range}`}</span>}
          <q className="quiet small">{row.written}</q>
        </span>
      </label>
    </li>
  );
}

export function LabReport({ person }: { person: Person }) {
  const { reloadPeople } = useApp();
  const [text, setText] = useState("");
  const [report, setReport] = useState<Schemas["LabReport"] | null>(null);
  const [left, setLeft] = useState<number[]>([]);
  const [collected, setCollected] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [failure, setFailure] = useState<ReactNode>(null);
  const isShown = useIsShown();
  const params = { path: { person_id: person.id } };
  const lines = report?.rows.map((row) => row.line).filter((line) => !left.includes(line)) ?? [];

  async function attempt(work: () => Promise<void>, sure: string, unsure: string) {
    setBusy(true);
    setResult(null);
    setFailure(null);
    try {
      await work();
    } catch (error) {
      if (isShown()) setFailure(<LateFailure error={error} personId={person.id} sure={sure} unsure={unsure} />);
    }
    setBusy(false);
  }

  const read = () =>
    attempt(
      async () => {
        const found = await send(api.POST("/api/people/{person_id}/read/lab-report", { params, body: { text } }));
        setReport(found);
        setLeft([]);
        setCollected(found.collected ?? "");
      },
      "The report could not be read.",
      "The report could not be read.",
    );

  const save = () =>
    attempt(
      async () => {
        setResult(await send(api.POST("/api/people/{person_id}/import/lab-report", { params, body: { text, collected, lines } })));
        setText("");
        setReport(null);
        reloadPeople();
      },
      "Nothing was added.",
      "The results may have been added. Look at Results before you add them again.",
    );

  return (
    <section aria-label="Read a lab report" className="lab-report">
      <h2>Read a lab report for {person.name}</h2>
      <p>Open the report, select all of its text, copy it and paste it here. You choose what is saved.</p>
      <label>
        Text of the report
        <textarea
          rows={report ? 4 : 8}
          value={text}
          disabled={busy}
          onChange={(event) => {
            setText(event.target.value);
            setReport(null);
          }}
        />
      </label>
      {!report && (
        <button disabled={busy || !text.trim()} onClick={read}>
          Read the report
        </button>
      )}
      {result && <Outcome result={result} />}
      {failure}
      {report && (
        <>
          <Notice>{report.patient ? `The report is for ${report.patient}.` : `The report does not say whose it is. Check that it belongs to ${person.name}.`}</Notice>
          {report.rows.length > 0 ? (
            <>
              <h3>{countOf(report.rows.length, "result")} found</h3>
              <p>Compare each one with the line it came from. Untick any that is wrong.</p>
              <ul className="found">
                {report.rows.map((row) => (
                  <Row key={row.line} row={row} chosen={!left.includes(row.line)} onChange={() => setLeft(left.includes(row.line) ? left.filter((line) => line !== row.line) : [...left, row.line])} />
                ))}
              </ul>
              <label className="day">
                Day the sample was taken
                <input type="date" max={today()} value={collected} onChange={(event) => setCollected(event.target.value)} />
              </label>
              <button className="primary" disabled={busy || !collected || lines.length === 0} onClick={save}>
                {`Add ${countOf(lines.length, "result")}`}
              </button>
            </>
          ) : (
            <p>No results were found in this text. The app reads reports that print each test on its own line, with a unit, a range or a flag.</p>
          )}
          {report.unread.length > 0 && (
            <Fold title={`${countOf(report.unread.length, "line")} with a number, not read`} level="h3" isOpen={report.rows.length === 0}>
              <p className="quiet">Nothing from these lines is saved. If one is a result, add it by hand.</p>
              <ul className="unread">
                {keyed(report.unread, String).map(([key, line]) => (
                  <li key={key}>{line}</li>
                ))}
              </ul>
            </Fold>
          )}
        </>
      )}
    </section>
  );
}
