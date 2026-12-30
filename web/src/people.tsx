import { createContext, useContext, useState, type FormEvent, type ReactNode } from "react";
import { api, send, type Person, type RecordType, type Schemas } from "./api/client";
import { messageOf, Notice } from "./ui";

export type AppData = {
  people: Person[];
  recordTypes: RecordType[];
  ai: Schemas["AiSettings"];
  demo: boolean;
  /** Load the profiles again after one is added, changed, locked or unlocked. */
  reloadPeople: () => void;
  /** Say that every record was replaced, here and in the other tabs. */
  recordsReplaced: () => void;
  /** Read the AI settings again after a key is saved. */
  reloadAi: () => Promise<void>;
  /**
   * Show something above the page until it is closed, even if the page underneath is replaced. With a
   * person it says whose record it is about, and goes when their profile locks.
   */
  announce: (message: ReactNode, personId?: number | null) => void;
};

export const AppContext = createContext<AppData | null>(null);

export function useApp(): AppData {
  const data = useContext(AppContext);
  if (!data) throw new Error("useApp needs the app around it");
  return data;
}

const COLORS = 6;

/** Each person keeps one color everywhere, so a glance says whose record is open. */
export function colorOf(people: Person[], personId: number): string {
  const position = people.map((person) => person.id).sort((a, b) => a - b).indexOf(personId);
  return `person-${Math.max(0, position) % COLORS}`;
}

export function Unlock({ person }: { person: Person }) {
  const { reloadPeople } = useApp();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function unlock(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await send(api.POST("/api/people/{person_id}/unlock", { params: { path: { person_id: person.id } }, body: { password } }));
      reloadPeople();
    } catch (failure) {
      setError(messageOf(failure));
      setPassword("");
      setBusy(false);
    }
  }

  return (
    <form className="unlock" onSubmit={unlock}>
      <h1>This profile is locked</h1>
      <p>Enter its password to see the records. It locks again after 15 quiet minutes.</p>
      {person.password_hint && <p className="quiet">Hint: {person.password_hint}</p>}
      {error && <Notice tone="problem">{error}</Notice>}
      <label>
        Password
        <input type="password" autoComplete="current-password" required autoFocus value={password} onChange={(event) => setPassword(event.target.value)} />
      </label>
      <button className="primary" disabled={busy}>
        Unlock profile
      </button>
    </form>
  );
}
