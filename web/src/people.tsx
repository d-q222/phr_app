import { createContext, useCallback, useContext, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { api, send, type Person, type RecordType, type Schemas } from "./api/client";
import { messageOf, Notice } from "./ui";

export type AppData = {
  people: Person[];
  recordTypes: RecordType[];
  ai: Schemas["AiSettings"];
  demo: boolean;
  reloadPeople: () => void;
  recordsReplaced: () => void;
  announce: (message: ReactNode, personId?: number | null) => void;
};

export const AppContext = createContext<AppData | null>(null);

export function useApp(): AppData {
  const data = useContext(AppContext);
  if (!data) throw new Error("useApp needs the app around it");
  return data;
}

export function voiceOf(person: Person) {
  const isSelf = ["", "self"].includes((person.relationship ?? "").trim().toLowerCase());
  const name = person.name.split(" ")[0] ?? person.name;
  return isSelf
    ? { You: "You", your: "your", Your: "Your", see: "see", take: "take" }
    : { You: name, your: `${name}'s`, Your: `${name}'s`, see: "sees", take: "takes" };
}

type Turn = { question: string; answer: Schemas["AiAnswer"] };
type Talk = { turns: Turn[]; question: string; waitingFor: symbol | null; error: string | null };
type ChangeTalk = (personId: number, change: (talk: Talk) => Talk) => void;
const NEW_TALK: Talk = { turns: [], question: "", waitingFor: null, error: null };
const TalksContext = createContext<{ talks: Record<number, Talk>; change: ChangeTalk } | null>(null);

export function KeepTalks({ children }: { children: ReactNode }) {
  const { people } = useApp();
  const [talks, setTalks] = useState<Record<number, Talk>>({});
  const open = Object.entries(talks).filter(([id]) => people.some((person) => person.id === Number(id) && !person.locked));
  if (open.length < Object.keys(talks).length) setTalks(Object.fromEntries(open));
  const change = useCallback<ChangeTalk>((personId, changeOne) => {
    setTalks((current) => {
      const before = current[personId] ?? NEW_TALK;
      const after = changeOne(before);
      return after === before ? current : { ...current, [personId]: after };
    });
  }, []);
  const value = useMemo(() => ({ talks, change }), [talks, change]);
  return <TalksContext value={value}>{children}</TalksContext>;
}

export function useTalk(personId: number): [Talk, (change: (talk: Talk) => Talk) => void] {
  const kept = useContext(TalksContext);
  if (!kept) throw new Error("useTalk needs the app around it");
  const { talks, change } = kept;
  return [talks[personId] ?? NEW_TALK, useCallback((changeOne) => change(personId, changeOne), [change, personId])];
}

const COLORS = 6;

export function colorOf(people: Person[], personId: number): string {
  const position = people.map((person) => person.id).toSorted((a, b) => a - b).indexOf(personId);
  return `person-${Math.max(0, position) % COLORS}`;
}

export function Unlock({ person }: { person: Person }) {
  const { reloadPeople } = useApp();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const focusOnMount = useCallback((input: HTMLInputElement | null) => input?.focus(), []);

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
        <input type="password" autoComplete="current-password" required ref={focusOnMount} value={password} onChange={(event) => setPassword(event.target.value)} />
      </label>
      <button className="primary" disabled={busy}>
        Unlock profile
      </button>
    </form>
  );
}
