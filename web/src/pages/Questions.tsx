import { useState, type FormEvent } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { dayInWords } from "../format";
import { Icon } from "../icons";
import { useApp } from "../people";
import { messageOf, Notice } from "../ui";
import type { FolderState } from "./folder";
import "./care.css";

export function QuestionBox({ state, label, start = "" }: { state: FolderState; label: string; start?: string }) {
  const [text, setText] = useState(start);
  const [isSaved, setIsSaved] = useState(false);
  async function save(event: FormEvent) {
    event.preventDefault();
    const question = text.trim();
    if (!question) return;
    setText("");
    if (await state.ask(question)) setIsSaved(true);
    else setText(question);
  }
  return (
    <form className="question-box" onSubmit={save}>
      <label>
        <span>{label}</span>
        <input
          type="text"
          maxLength={500}
          value={text}
          autoComplete="off"
          onChange={(event) => {
            setText(event.target.value);
            setIsSaved(false);
          }}
        />
      </label>
      <button disabled={!text.trim()}>Add question</button>
      <output>{isSaved && !text && "Added to the folder."}</output>
    </form>
  );
}

export function Questions({ state }: { state: FolderState }) {
  const { questions, suggestions, visit } = state.folder;
  return (
    <section id="questions" className="no-print" aria-label="Questions to ask">
      <h2>What do you want to ask{visit.provider ? ` ${visit.provider}` : ""}?</h2>
      {questions.length > 0 && (
        <ol className="questions">
          {questions.map((question) => (
            <li key={question.id}>
              <span>{question.text}</span>
              <button className="link quiet" aria-label={`Remove: ${question.text}`} onClick={() => void state.drop(question)}>
                Remove
              </button>
            </li>
          ))}
        </ol>
      )}
      <QuestionBox state={state} label="Your own question" />
      {suggestions.length > 0 && (
        <>
          <h3>Or pick one written from the records</h3>
          <ul className="suggestions">
            {suggestions.map((text) => (
              <li key={text}>
                <button onClick={() => void state.ask(text)}>
                  <Icon name="plus" />
                  {text}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

type Left = Schemas["LeftQuestions"];

export function LeftQuestions({ person, left, onAnswered }: { person: Person; left: Left[]; onAnswered: () => void }) {
  if (!left.length) return null;
  return (
    <section aria-label="Questions still open">
      <h2>What did you find out?</h2>
      {left.map(({ visit, questions }) => (
        <div key={visit ? String(visit.id) : "none"}>
          <p className="quiet">{visit ? `Questions for ${visit.provider || visit.title}, ${dayInWords(visit.appointment_date)}` : "Questions for a visit that is no longer booked. They move to the next visit you add."}</p>
          <ul className="rows">
            {questions.map((question) => (
              <Answer key={question.id} person={person} question={question} onAnswered={onAnswered} />
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

function Answer({ person, question, onAnswered }: { person: Person; question: Schemas["Question"]; onAnswered: () => void }) {
  const { demo } = useApp();
  const [notes, setNotes] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const path = { person_id: person.id, table: "reminders" as const, record_id: question.id };
      await send(api.PATCH("/api/people/{person_id}/records/{table}/{record_id}", { params: { path }, body: { status: "Completed", ...(notes.trim() && { notes: notes.trim() }) } }));
      onAnswered();
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }
  return (
    <li>
      <h3>{question.text}</h3>
      {problem && <Notice tone="problem">{problem}</Notice>}
      {!demo && (
        <form className="question-box" onSubmit={save}>
          <label>
            <span>The answer, if you want to keep it</span>
            <input type="text" value={notes} autoComplete="off" onChange={(event) => setNotes(event.target.value)} />
          </label>
          <button disabled={busy}>{notes.trim() ? "Save the answer" : "Mark as asked"}</button>
        </form>
      )}
    </li>
  );
}
