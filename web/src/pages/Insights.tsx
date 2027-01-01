import { useCallback, useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { dayInWords, formatDate, keyed } from "../format";
import { Flag } from "../flags";
import { Icon, type IconName } from "../icons";
import { useApp } from "../people";
import { Period, useDateRange } from "../Report";
import { hrefFor } from "../route";
import { Load, messageOf, Notice, PageTitle, Pick, useLoad } from "../ui";
import { AiAnswer, AiStatus } from "./AiAnswer";
import "./app-pages.css";

type Focus = NonNullable<Schemas["InsightRequest"]["focus"]>[number];
type Choice = { focus: Focus; icon: IconName; hasDates?: boolean; page?: string; open?: string };
const EVERYTHING: Choice = { focus: "Everything", icon: "records", hasDates: true };
const CHOICES: Choice[] = [
  EVERYTHING,
  { focus: "Lab results", icon: "labs", hasDates: true, page: "results", open: "See them on a chart" },
  { focus: "Medicines", icon: "medicines", page: "medicines", open: "Open medicines" },
  { focus: "Symptoms", icon: "timeline", hasDates: true, page: "health_entries", open: "Open the health timeline" },
  { focus: "Activity and sleep", icon: "wearables", hasDates: true, page: "results", open: "See them on a chart" },
  { focus: "Weight", icon: "results", hasDates: true, page: "results", open: "See it on a chart" },
  { focus: "Next visit", icon: "visits", page: "visits", open: "Open the visit folder" },
  { focus: "To do", icon: "reminders", page: "reminders", open: "Open reminders" },
];

type Written = { answer: Schemas["AiAnswer"]; disclaimer: string; about: string };

export function Insights({ person }: { person: Person }) {
  const { ai } = useApp();
  const range = useDateRange();
  const [chosen, setChosen] = useState([EVERYTHING]);
  const [written, setWritten] = useState<Written | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const hasDates = chosen.some((choice) => choice.hasDates);
  const { page, open } = chosen.length === 1 && chosen[0] ? chosen[0] : {};
  const focus = chosen.map((choice) => choice.focus).join(", ");
  const ready = !hasDates || range.ready;
  const [start, end] = hasDates && range.ready ? [range.start, range.end] : [null, null];
  const ask = useCallback(
    (use_ai: boolean) => send(api.POST("/api/people/{person_id}/insights", { params: { path: { person_id: person.id } }, body: { start, end, focus: chosen.map((choice) => choice.focus), use_ai } })),
    [person.id, start, end, chosen],
  );
  const load = useCallback(() => ask(false), [ask]);
  const report = useLoad(load);
  const dates = [start && `from ${formatDate(start)}`, end && `to ${formatDate(end)}`].filter(Boolean).join(" ");
  const about = ai.replay ? "Everything recorded" : [focus, dates].filter(Boolean).join(", ");

  function choose(choice: Choice, isOn: boolean) {
    const others = chosen.filter((item) => item !== choice && item !== EVERYTHING);
    const next = isOn && choice !== EVERYTHING ? CHOICES.filter((item) => item === choice || others.includes(item)) : isOn ? [] : others;
    setChosen(next.length ? next : [EVERYTHING]);
  }

  async function write() {
    setBusy(true);
    setWritten(null);
    setError(null);
    try {
      const { ai: answer, disclaimer } = await ask(true);
      if (answer) setWritten({ answer, disclaimer, about });
    } catch (failure) {
      setError(messageOf(failure));
    }
    setBusy(false);
  }

  return (
    <>
      <PageTitle title="Health insights">Pick what to look at. The app writes a report from these records. It is not a diagnosis.</PageTitle>
      <fieldset className="picks picks-even">
        <legend>What do you want to look at? Choose one or more.</legend>
        {CHOICES.map((choice) => (
          <Pick key={choice.focus} icon={choice.icon} checked={chosen.includes(choice)} onChange={(isOn) => choose(choice, isOn)}>
            {choice.focus}
          </Pick>
        ))}
      </fieldset>
      <section className="insight" aria-label="Report">
        <div className="toolbar">
          <h2>{focus}</h2>
          {hasDates && <Period range={range} />}
          {page && open && (
            <a className="button" href={hrefFor(person.id, page)}>
              {open}
              <Icon name="forward" />
            </a>
          )}
        </div>
        {ready ? (
          <Load from={report} what="The report">
            {({ groups, warning, disclaimer }) => (
              <>
                {warning && <Notice>{warning}</Notice>}
                {groups.length === 0 && <p className="empty">Nothing is recorded for this{dates && ` ${dates}`}.</p>}
                {groups.map((group) => (
                  <Lines key={group.heading} group={group} />
                ))}
                <p className="quiet small">{disclaimer}</p>
              </>
            )}
          </Load>
        ) : (
          <p className="quiet">Finish the dates to see the report.</p>
        )}
      </section>
      <section aria-label="AI report" className="aside">
        <h2>{ai.replay ? "Read a sample AI report" : "Have the AI model write one"}</h2>
        <p>{ai.replay ? "The sample covers everything recorded." : "It covers the same choice, in sentences. Every sentence is checked against the records."}</p>
        <button disabled={busy || !ready} onClick={write}>
          {busy ? "Writing" : "Make an AI report"}
        </button>
        <AiStatus />
      </section>
      <section aria-live="polite">
        {error && <Notice tone="problem">The report could not be made. {error}</Notice>}
        {written && (
          <div className="document">
            <h2>{ai.replay ? "Recorded sample AI report" : "AI report"}</h2>
            <p className="quiet">{written.about}.</p>
            <AiAnswer answer={written.answer} personId={person.id} />
            <p className="quiet small">{written.disclaimer}</p>
          </div>
        )}
      </section>
    </>
  );
}

function Lines({ group }: { group: Schemas["Group"] }) {
  return (
    <div className={group.heading === "At a glance" ? "ledger glance" : "ledger"}>
      <h3>{group.heading}</h3>
      <ul>
        {keyed(group.lines, (line) => `${line.name} ${line.detail} ${line.date}`).map(([key, line]) => (
          <li key={key}>
            {line.name ? <strong>{line.name}</strong> : <span>{line.detail}</span>}
            {(line.name || line.date) && (
              <p className="value">
                {line.name && <b>{line.detail}</b>}
                <Flag flag={line.flag} />
                {line.date && <small>{dayInWords(line.date)}</small>}
              </p>
            )}
            {line.note && <p className="quiet">{line.note}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}
