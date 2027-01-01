import { useCallback, useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { dayInWords } from "../format";
import { useApp } from "../people";
import { hrefFor } from "../route";
import { Load, messageOf, Notice, PageTitle, useLoad } from "../ui";
import "./care.css";

const WEEK = 7;

function aWeekFromNow() {
  const day = new Date();
  day.setDate(day.getDate() + WEEK);
  return [day.getFullYear(), String(day.getMonth() + 1).padStart(2, "0"), String(day.getDate()).padStart(2, "0")].join("-");
}

export function Healthy({ person }: { person: Person }) {
  const advice = useLoad(useCallback(() => send(api.GET("/api/people/{person_id}/healthy-living", { params: { path: { person_id: person.id } } })), [person.id]));
  const name = person.name.split(" ")[0];
  return (
    <>
      <PageTitle title="Stay healthy">
        What official guidelines advise for people of {name}'s age. A doctor who knows {name} may advise something different, and that comes first.
      </PageTitle>
      <Load from={advice} what="Advice">
        {({ knows_age, habits }) =>
          knows_age ? (
            habits.map((habit) => <HabitCard key={habit.id} person={person} habit={habit} />)
          ) : (
            <Notice>
              This advice depends on age, and no usable birth date is recorded. <a href={hrefFor(null, "family")}>Add a birth date</a>
            </Notice>
          )
        }
      </Load>
      <section className="talk-now" aria-label="Help right now">
        <h2>Need to talk to someone now?</h2>
        <p>
          Call or text <a href="tel:988">988</a>, or{" "}
          <a href="https://988lifeline.org/get-help/" target="_blank" rel="noreferrer">
            chat online
          </a>
          . It is free, at any hour, in the United States. In an emergency, call <a href="tel:911">911</a>.
        </p>
      </section>
    </>
  );
}

function HabitCard({ person, habit }: { person: Person; habit: Schemas["Habit"] }) {
  return (
    <section className="habit" aria-label={habit.title}>
      <header>
        <h2>{habit.title}</h2>
        <p className="amount">{habit.amount}</p>
        <p className="quiet small">Advice for {habit.ages}</p>
      </header>
      <div className="habit-body">
        <p>{habit.text}</p>
        {habit.readings.map((reading) => (
          <p key={reading.name} className="habit-reading">
            <a href={hrefFor(person.id, "results", reading.name)}>{reading.name} in the records</a>: {reading.latest} on {dayInWords(reading.date)}. {reading.said}
          </p>
        ))}
        {habit.ideas.length > 0 && <Ideas person={person} ideas={habit.ideas} />}
        <div>
          <h3>Learn more</h3>
          <p className="habit-links">
            {habit.links.map((link) => (
              <a key={link.url} href={link.url} target="_blank" rel="noreferrer">
                {link.title}
              </a>
            ))}
          </p>
        </div>
      </div>
    </section>
  );
}

function Ideas({ person, ideas }: { person: Person; ideas: string[] }) {
  const { demo } = useApp();
  const [added, setAdded] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  async function add(title: string) {
    setBusy(title);
    setProblem(null);
    try {
      const path = { person_id: person.id, table: "reminders" as const };
      await send(api.POST("/api/people/{person_id}/records/{table}", { params: { path }, body: { title, reminder_type: "Healthy habit", due_date: aWeekFromNow(), status: "Upcoming" } }));
      setAdded((now) => [...now, title]);
    } catch (failure) {
      setProblem(`"${title}" was not added. ${messageOf(failure)}`);
    }
    setBusy(null);
  }

  return (
    <div>
      <h3>Small steps to try</h3>
      {problem && <Notice tone="problem">{problem}</Notice>}
      <ul className="ideas">
        {ideas.map((idea) => (
          <li key={idea}>
            <span>{idea}</span>
            {added.includes(idea) ? (
              <output>On the to-do list for next week</output>
            ) : (
              !demo && (
                <button disabled={busy !== null} aria-label={`Add to the to-do list: ${idea}`} onClick={() => void add(idea)}>
                  Add to to-do
                </button>
              )
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
