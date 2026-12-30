import { useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { formatDate } from "../format";
import { useApp } from "../people";
import { DateRange, Report, useDateRange } from "../Report";
import { messageOf, Notice, PageTitle } from "../ui";
import "./app-pages.css";

type Focus = Schemas["InsightRequest"]["focus_area"];
const FOCUS_AREAS: Focus[] = [
  "General overview",
  "Medication adherence",
  "Lab trends",
  "Activity and sleep",
  "Weight trend",
  "Symptoms by body system",
  "Doctor visit preparation",
  "Follow-up reminders",
];
const PARTS = [
  ["medications", "medications"],
  ["allergies", "allergies"],
  ["labs", "labs"],
  ["health_entries", "health timeline"],
  ["appointments", "appointments"],
  ["reminders", "reminders"],
  ["wearables", "wearables"],
] as const;
const ALL_PARTS: Schemas["InsightRequest"]["include"] = {
  medications: true,
  allergies: true,
  labs: true,
  health_entries: true,
  appointments: true,
  reminders: true,
  wearables: true,
};

type Made = Schemas["InsightReport"] & { settings: string; kind: string };

export function Insights({ person }: { person: Person }) {
  const { ai } = useApp();
  const range = useDateRange();
  const [include, setInclude] = useState(ALL_PARTS);
  const [focus, setFocus] = useState<Focus>("General overview");
  const [consent, setConsent] = useState(false);
  const [made, setMade] = useState<Made | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const { start, end } = range;
  const included = PARTS.filter(([name]) => include[name]).map(([, label]) => label);
  const settings = [
    `Focus area: ${focus}.`,
    `Start date: ${start ? formatDate(start) : "none"}.`,
    `End date: ${end ? formatDate(end) : "none"}.`,
    `Included: ${included.join(", ") || "nothing"}.`,
  ].join(" ");

  async function make(useAi: boolean) {
    if (busy || !range.ready || (useAi && !consent)) return;
    setBusy(true);
    setMade(null);
    setError(null);
    try {
      const report = await send(
        api.POST("/api/people/{person_id}/insights", {
          params: { path: { person_id: person.id } },
          body: { start, end, focus_area: focus, include, use_ai: useAi, consent: useAi && consent },
        }),
      );
      const kind = !useAi ? "Rule-based report" : ai.replay ? "Recorded sample AI report" : "AI report";
      setMade({ ...report, settings, kind });
    } catch (failure) {
      setError(messageOf(failure));
    }
    setBusy(false);
  }

  return (
    <>
      <PageTitle title="Health insights">A report drawn from these records. It is not a diagnosis.</PageTitle>
      <DateRange range={range} />
      <fieldset className="checks">
        <legend>What to include</legend>
        {PARTS.map(([name, label]) => (
          <label key={name} className="check">
            <input type="checkbox" checked={include[name]} onChange={(event) => setInclude({ ...include, [name]: event.target.checked })} />
            Include {label}
          </label>
        ))}
      </fieldset>
      <div className="toolbar spaced">
        <label>
          Focus area
          <select value={focus} onChange={(event) => setFocus(event.target.value as Focus)}>
            {FOCUS_AREAS.map((area) => (
              <option key={area}>{area}</option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={busy || !range.ready} onClick={() => make(false)}>
          Make a rule-based report
        </button>
      </div>
      <section aria-label="AI report">
        <h2>AI report</h2>
        <p>
          {ai.replay
            ? "This is a recorded sample. No AI provider is called and nothing leaves this app."
            : "This sends the selected records to Zhipu AI. Do not include information you do not want sent."}
        </p>
        <label className="check consent">
          <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
          {ai.replay ? "I understand this is a recorded sample report and no data is sent." : "I understand selected profile context will be sent to Zhipu AI."}
        </label>
        <button disabled={busy || !consent || !range.ready} onClick={() => make(true)}>
          Make an AI report
        </button>
      </section>
      <section aria-live="polite">
        {busy && <p className="quiet">Making the report</p>}
        {error && <Notice tone="problem">The report could not be made. {error}</Notice>}
        {made && (
          <>
            <h2>{made.kind}</h2>
            {made.settings !== settings && <Notice>The settings above have changed since this report was made.</Notice>}
            <p className="quiet">{made.settings}</p>
            {made.warning && <Notice tone="problem">{made.warning}</Notice>}
            {made.provider_details && (
              <details>
                <summary>Provider details</summary>
                <p>{made.provider_details}</p>
              </details>
            )}
            <div className="document">
              <Report>{made.report}</Report>
            </div>
          </>
        )}
      </section>
    </>
  );
}
