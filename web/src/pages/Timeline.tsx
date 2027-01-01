import { useCallback, useState } from "react";
import { api, send, type Person, type RecordType } from "../api/client";
import { Undated } from "../charts/Charts";
import { byDay, happenedBy, storyOf, type Happened, type Kept, type Kind, type Story } from "../charts/timeline";
import { TimelineChart } from "../charts/TimelineChart";
import { Flag } from "../flags";
import { dayInWords, isFlagged, today, weekdayOf } from "../format";
import { Icon, type IconName } from "../icons";
import { useApp } from "../people";
import { hrefFor } from "../route";
import { Load, useLoad } from "../ui";
import { RecordPage } from "./RecordPage";
import "./care.css";

const ICONS: Record<Kind, IconName> = { note: "timeline", visit: "visits", result: "labs", medicine: "medicines" };

export function Timeline({ person }: { person: Person }) {
  const { recordTypes } = useApp();
  const load = useCallback(async (): Promise<Kept> => {
    const of = (table: RecordType["table"]) => send(api.GET("/api/people/{person_id}/records/{table}", { params: { path: { person_id: person.id, table } } }));
    const [entries, visits, labs, medicines] = await Promise.all([of("health_entries"), of("appointments"), of("lab_results"), of("medications")]);
    return { entries, visits, labs, medicines };
  }, [person.id]);
  const kept = useLoad(load);
  const type = recordTypes.find((item) => item.table === "health_entries");
  if (!type) return null;
  const overview = (
    <Load from={kept} what="The timeline">
      {(data) => {
        const story = storyOf(today(), data);
        return (
          <>
            {story && <Told person={person} story={story} />}
            <Undated count={happenedBy(today(), data).undated} from="the timeline" />
            <h2 className="every">Every note</h2>
          </>
        );
      }}
    </Load>
  );
  return <RecordPage personId={person.id} type={type} intro="Notes, visits, results and medicines, side by side in time." overview={overview} onChange={kept.reload} />;
}

function Told({ person, story }: { person: Person; story: Story }) {
  const [start, setStart] = useState<number | null>(null);
  const chosen = story.stretches.find((item) => item.start === start) ?? story.stretches.at(-1);
  if (!chosen) return null;
  const medicines = chosen.medicines.map(({ name, status }) => (["Active", "Completed"].includes(status) ? name : `${name} (${status.toLowerCase()})`));
  return (
    <section className="told" aria-label="What happened when">
      <p>{story.said} Drag the slider, or touch the picture, to read one part of it.</p>
      <TimelineChart story={story} chosen={chosen} onChoose={(stretch) => setStart(stretch.start)} />
      <div aria-live="polite">
        <h2>{chosen.label}</h2>
        {medicines.length > 0 && <p className="quiet">Medicines on record then: {[...new Set(medicines)].join(", ")}.</p>}
        <ol className="told-days">
          {byDay(chosen.events)
            .toReversed()
            .map(([day, events]) => (
              <li key={day}>
                <h3>
                  {dayInWords(day)} <small className="quiet">{weekdayOf(day)}</small>
                </h3>
                <ul>
                  {events
                    .filter((event) => event.kind !== "result")
                    .map((event) => (
                      <li key={event.key}>
                        <Icon name={ICONS[event.kind]} />
                        <div>
                          <strong>{event.title}</strong>
                          {event.severity !== null && <span className="quiet"> Severity {event.severity} of 10</span>}
                          {event.detail && <span className="quiet"> {event.detail}</span>}
                          {event.note && <p>{event.note}</p>}
                        </div>
                      </li>
                    ))}
                  <Results person={person} results={events.filter((event) => event.kind === "result")} />
                </ul>
              </li>
            ))}
        </ol>
      </div>
    </section>
  );
}

function Results({ person, results }: { person: Person; results: Happened[] }) {
  if (!results.length) return null;
  const ordered = results.toSorted((a, b) => Number(isFlagged(b.flag)) - Number(isFlagged(a.flag)) || a.title.localeCompare(b.title));
  return (
    <li>
      <Icon name={ICONS.result} />
      <ul className="told-results">
        {ordered.map((result) => (
          <li key={result.key}>
            <a href={hrefFor(person.id, "results", result.title)}>{result.title}</a> {result.detail} <Flag flag={isFlagged(result.flag) ? result.flag : null} />
          </li>
        ))}
      </ul>
    </li>
  );
}
