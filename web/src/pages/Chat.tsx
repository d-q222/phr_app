import { useState, type FormEvent } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { useApp } from "../people";
import { Report } from "../Report";
import { hrefFor } from "../route";
import { messageOf, Notice, PageTitle } from "../ui";
import "./app-pages.css";

type Turn = Schemas["Turn"];
const HISTORY_SENT = 7;

export function Chat({ person }: { person: Person }) {
  const { ai, demo } = useApp();
  const noKey = !demo && !ai.replay && !ai.key_configured;
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canSend = consent && !busy && !noKey && question.trim() !== "";

  async function ask(event?: FormEvent) {
    event?.preventDefault();
    if (!canSend) return;
    setBusy(true);
    setError(null);
    try {
      const reply = await send(
        api.POST("/api/people/{person_id}/chat", {
          params: { path: { person_id: person.id } },
          body: { question, history: turns.slice(-HISTORY_SENT), consent },
        }),
      );
      setTurns([...turns, { role: "user", content: question }, { role: "assistant", content: reply.answer }]);
      setQuestion("");
    } catch (failure) {
      setError(messageOf(failure));
    }
    setBusy(false);
  }

  return (
    <>
      <PageTitle title="AI chat">Questions about {person.name}'s records. This conversation is not saved.</PageTitle>
      <Notice>{ai.replay ? "Replies here are recorded sample text. No AI provider is called and nothing leaves this app." : ai.privacy_notice}</Notice>
      {noKey && (
        <Notice tone="problem">
          No AI key is configured, so questions cannot be sent. <a href={hrefFor(null, "settings")}>Open AI settings</a>
        </Notice>
      )}
      <label className="check consent">
        <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
        {ai.replay ? "I understand this is a recorded sample reply and no data is sent." : "I understand selected profile context will be sent to Zhipu AI."}
      </label>
      <div role="log" aria-live="polite" aria-label="Conversation" className="conversation">
        {turns.map((turn, index) => (
          <div key={index} className={`turn turn-${turn.role}`}>
            <h3>{turn.role === "user" ? "You" : "Assistant"}</h3>
            {turn.role === "user" ? <p>{turn.content}</p> : <Report>{turn.content}</Report>}
          </div>
        ))}
        {busy && <p className="quiet">Waiting for an answer</p>}
      </div>
      {error && <Notice tone="problem">No answer was received. {error} Your question is still in the box.</Notice>}
      <h2 className="examples-title">Example questions</h2>
      <div className="examples">
        {ai.example_questions.map((example) => (
          <button key={example} type="button" disabled={busy} onClick={() => setQuestion(example)}>
            {example}
          </button>
        ))}
      </div>
      <form onSubmit={ask}>
        {demo && <p className="quiet">This public demo answers only the example questions, so typing is turned off. Choose one above.</p>}
        <div className="field">
          <label>
            <span>Your question</span>
            <textarea
              rows={3}
              maxLength={4000}
              value={question}
              readOnly={demo || busy}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) void ask(event);
              }}
            />
          </label>
        </div>
        <div className="dialog-buttons">
          <button className="primary" disabled={!canSend}>
            Send question
          </button>
          <button
            type="button"
            disabled={busy || turns.length === 0}
            onClick={() => {
              setTurns([]);
              setError(null);
            }}
          >
            Clear chat
          </button>
        </div>
        {!consent && <p className="quiet">Tick the box above to send. Ctrl or Cmd with Enter also sends.</p>}
      </form>
    </>
  );
}
