import type { Schemas } from "../api/client";
import { useApp } from "../people";
import { Report } from "../Report";
import { hrefFor } from "../route";
import { Notice } from "../ui";

type Answer = Schemas["AiAnswer"];

export function AiStatus() {
  const { ai } = useApp();
  return (
    <>
      <Notice>{ai.replay ? "These answers are recorded samples from a local model. Each one is checked against the records again as you read it." : ai.privacy_notice}</Notice>
      <p className="quiet">In an emergency, call 911 or your local emergency number. This app cannot judge your health.</p>
      {ai.problem && <Notice tone="problem">{ai.problem} Until then the app writes each answer itself from the records.</Notice>}
    </>
  );
}

export function AiAnswer({ answer, personId, text = answer.text }: { answer: Answer; personId: number; text?: string }) {
  const leftOut = answer.left_out === 1 ? "1 sentence was" : `${answer.left_out} sentences were`;
  return (
    <>
      <Report>{text}</Report>
      <p className="quiet">
        {answer.written_by === "app" ? "The app wrote this answer from the records." : "Written by the local model. Every sentence was checked against the records."}
        {answer.left_out > 0 && ` ${leftOut} left out because the records do not say that.`}
      </p>
      {answer.problem && <p className="quiet">{answer.problem}</p>}
      {answer.sources.length > 0 && (
        <details>
          <summary>Records used ({answer.sources.length})</summary>
          <ul>
            {answer.sources.map((source) => (
              <li key={`${source.table}-${source.id}`}>
                <a href={hrefFor(personId, source.table)}>{source.label}</a>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
