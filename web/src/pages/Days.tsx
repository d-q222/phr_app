import { Fragment, useState } from "react";
import type { Schemas } from "../api/client";
import { dayInWords, isFlagged, keyed, weekdayOf } from "../format";
import { Flag, isCritical } from "../flags";

type Day = Schemas["RecordedDay"];
type Kind = Day["items"][number]["kind"];

const KINDS: Record<Kind, { name: string; piece: string }> = {
  reading: { name: "Reading", piece: "M0 0H20A20 20 0 0 1 0 20Z" },
  result: { name: "Lab result", piece: "M0 0H20V20Z" },
  note: { name: "Note", piece: "M3 3H17V7H3ZM3 11H17V15H3Z" },
  visit: { name: "Visit", piece: "M10 2 18 10 10 18 2 10Z" },
  medicine: { name: "Medicine", piece: "M10 3A7 7 0 1 0 10 17A7 7 0 1 0 10 3Z" },
};

function Square({ day }: { day: Day }) {
  const kinds = [...new Set(day.items.map((item) => item.kind))];
  return (
    <svg viewBox="0 0 40 40" aria-hidden="true">
      {[0, 1, 2, 3].map((corner) => {
        const kind = kinds[corner % kinds.length];
        return kind && <path key={corner} d={KINDS[kind].piece} transform={`rotate(${corner * 90} 20 20)`} />;
      })}
    </svg>
  );
}

const SHOWN = 14;

export function Days({ days }: { days: Day[] }) {
  const [chosen, setChosen] = useState(days.at(-1)?.date);
  const shown = days.slice(-SHOWN);
  const day = shown.find((item) => item.date === chosen) ?? shown.at(-1);
  if (!day) return null;
  return (
    <section aria-label="Days with something recorded">
      <h2>Days with something recorded</h2>
      <p className="quiet">Choose a square to see that day. There is no need to fill the days between.</p>
      <div className="days">
        {shown.map((item) => {
          const flag = item.items.find((entry) => isCritical(entry.flag)) ?? item.items.find((entry) => isFlagged(entry.flag));
          return (
            <button key={item.date} aria-pressed={item === day} aria-label={`${dayInWords(item.date)}, ${item.items.length} recorded${flag ? `, one flagged ${flag.flag}` : ""}`} onClick={() => setChosen(item.date)}>
              <Square day={item} />
            </button>
          );
        })}
      </div>
      <div className="day-items" aria-live="polite">
        <h3>
          {weekdayOf(day.date)}, {dayInWords(day.date)}
        </h3>
        <ul>
          {[...Map.groupBy(day.items, (item) => item.kind)].map(([kind, items]) => (
            <li key={kind}>
              <span className="quiet">{items.length === 1 ? KINDS[kind].name : `${KINDS[kind].name}s`}</span>
              <span>
                {keyed(items, (item) => item.text).map(([key, item], index) => (
                  <Fragment key={key}>
                    {index > 0 && ", "}
                    {item.text}
                    <Flag flag={isFlagged(item.flag) ? item.flag : null} />
                  </Fragment>
                ))}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
