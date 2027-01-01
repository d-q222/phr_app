import { useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { useApp } from "../people";
import { messageOf, Notice } from "../ui";
import { AiAnswer } from "./AiAnswer";

export function Explain({ person, question }: { person: Person; question: string }) {
  const { demo } = useApp();
  const [answer, setAnswer] = useState<Schemas["AiAnswer"] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (demo) return null;

  async function ask() {
    setBusy(true);
    setProblem(null);
    try {
      setAnswer(await send(api.POST("/api/people/{person_id}/chat", { params: { path: { person_id: person.id } }, body: { question, history: [] } })));
    } catch (failure) {
      setProblem(messageOf(failure));
    }
    setBusy(false);
  }

  return (
    <div className="explain" aria-live="polite">
      {answer ? (
        <>
          <h3>What the records say</h3>
          <AiAnswer answer={answer} personId={person.id} />
          <p className="quiet small">This is not a diagnosis. A doctor can say what it means.</p>
        </>
      ) : (
        <button disabled={busy} onClick={() => void ask()}>
          {busy ? "Reading the records" : "Ask the AI what the records say"}
        </button>
      )}
      {problem && <Notice tone="problem">No answer was received. {problem}</Notice>}
    </div>
  );
}
