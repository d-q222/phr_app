import { useState } from "react";
import { api, send, type HealthRecord, type Person } from "../api/client";
import { dayInWords } from "../format";
import { Icon } from "../icons";
import { useApp } from "../people";
import { hrefFor } from "../route";
import { isLocked, messageOf, Notice, useIsShown } from "../ui";

const SHOWN = 4;

function dueText(item: HealthRecord) {
  if (item.when === "undated") return `Due date could not be read: ${item.due_date}`;
  return item.when === "overdue" ? `Overdue since ${dayInWords(item.due_date)}` : `Due ${dayInWords(item.due_date)}`;
}

export function ToDo({ person, items }: { person: Person; items: HealthRecord[] }) {
  const { demo, announce } = useApp();
  const isShown = useIsShown();
  const [done, setDone] = useState<Value[]>([]);
  const [problem, setProblem] = useState<string | null>(null);

  async function mark(item: HealthRecord, isDone: boolean) {
    const change = (add: boolean) => setDone((now) => (add ? [...now, item.id ?? null] : now.filter((id) => id !== item.id)));
    setProblem(null);
    change(isDone);
    if (demo) return;
    try {
      const path = { person_id: person.id, table: "reminders" as const, record_id: Number(item.id) };
      await send(api.PATCH("/api/people/{person_id}/records/{table}/{record_id}", { params: { path }, body: { status: isDone ? "Completed" : (item.status ?? "Upcoming") } }));
    } catch (error) {
      change(!isDone);
      const text = `${item.title} was not changed. ${messageOf(error)}`;
      if (isShown()) setProblem(text);
      else if (!isLocked(error)) announce(text, person.id);
    }
  }

  return (
    <section aria-label="To do">
      <h2>To do</h2>
      {problem && <Notice tone="problem">{problem}</Notice>}
      {items.length === 0 && <p className="quiet">Nothing is waiting.</p>}
      <ul className="tasks">
        {items.slice(0, SHOWN).map((item) => {
          const isDone = done.includes(item.id ?? null);
          return (
            <li key={String(item.id)} className={isDone ? "is-done" : undefined}>
              <label>
                <input type="checkbox" className="hidden" checked={isDone} onChange={(event) => void mark(item, event.target.checked)} />
                <span className={isDone ? "tick is-ticked" : "tick"}>
                  <Icon name="check" />
                </span>
                <span>
                  <strong>{item.title}</strong>
                  <small className={item.when === "ahead" || isDone ? undefined : "is-late"}>{isDone ? "Done" : dueText(item)}</small>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {items.length > SHOWN && (
        <p className="more">
          <a href={hrefFor(person.id, "reminders")}>{items.length - SHOWN} more reminders</a>
        </p>
      )}
    </section>
  );
}

type Value = HealthRecord[string];
