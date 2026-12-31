import { api, send, type Person } from "../api/client";
import { keyed } from "../format";
import { useApp, useTalk } from "../people";
import { messageOf, Notice, PageTitle } from "../ui";
import { AiAnswer, AiStatus } from "./AiAnswer";
import "./app-pages.css";

const TURNS_SENT = 3;

export function Chat({ person }: { person: Person }) {
  const { ai, demo } = useApp();
  const [{ turns, question, waitingFor, error }, change] = useTalk(person.id);
  const busy = waitingFor !== null;
  const canSend = !busy && question.trim() !== "";

  async function ask(asked: string) {
    if (busy || asked.trim() === "") return;
    const ticket = Symbol(asked);
    change((talk) => ({ ...talk, question: asked, waitingFor: ticket, error: null }));
    try {
      const history = turns.slice(-TURNS_SENT).flatMap((turn) => [
        { role: "user" as const, content: turn.question },
        { role: "assistant" as const, content: turn.answer.text },
      ]);
      const answer = await send(
        api.POST("/api/people/{person_id}/chat", {
          params: { path: { person_id: person.id } },
          body: { question: asked, history },
        }),
      );
      change((talk) => (talk.waitingFor === ticket ? { turns: [...talk.turns, { question: asked, answer }], question: "", waitingFor: null, error: null } : talk));
    } catch (failure) {
      change((talk) => (talk.waitingFor === ticket ? { ...talk, waitingFor: null, error: messageOf(failure) } : talk));
    }
  }

  return (
    <>
      <PageTitle title="Ask the records">Questions about {person.name}'s records. This conversation stays until you clear it, the profile locks or this window closes.</PageTitle>
      <div role="log" aria-live="polite" aria-label="Conversation" className="conversation">
        {keyed(turns, (turn) => turn.question).map(([key, turn]) => (
          <article key={key}>
            <div className="turn turn-user">
              <h3>You</h3>
              <p>{turn.question}</p>
            </div>
            <div className="turn turn-assistant">
              <h3>Answer</h3>
              <AiAnswer answer={turn.answer} personId={person.id} />
            </div>
          </article>
        ))}
        {busy && <p className="quiet">Waiting for an answer</p>}
      </div>
      {error && (
        <Notice tone="problem">
          No answer was received. {error} {demo ? "Choose it again." : "Your question is still in the box."}
        </Notice>
      )}
      {!demo && (
        <form
          className="ask"
          onSubmit={(event) => {
            event.preventDefault();
            void ask(question);
          }}
        >
          <div className="field">
            <label>
              <span>Your question</span>
              <textarea
                rows={2}
                maxLength={4000}
                value={question}
                readOnly={busy}
                onChange={(event) => change((talk) => ({ ...talk, question: event.target.value }))}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) void ask(question);
                }}
              />
            </label>
          </div>
          <div className="dialog-buttons">
            <button className="primary" disabled={!canSend}>
              Send question
            </button>
            {turns.length > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => change((talk) => ({ ...talk, turns: [], error: null }))}
              >
                Clear chat
              </button>
            )}
            <span className="quiet">Ctrl or Cmd with Enter also sends.</span>
          </div>
        </form>
      )}
      <h2 className="examples-title">{demo ? "Choose a question" : "Or start with one of these"}</h2>
      <div className="examples">
        {ai.example_questions.map((example) => (
          <button key={example} type="button" disabled={busy} onClick={() => void ask(example)}>
            {example}
          </button>
        ))}
      </div>
      {demo && <p className="quiet">This public demo answers only these questions.</p>}
      <AiStatus />
    </>
  );
}
