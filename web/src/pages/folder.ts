import { useEffect, useRef, useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { useApp } from "../people";
import { isLocked, messageOf, useIsShown } from "../ui";

export type Folder = Schemas["Folder"];
export type SheetId = Schemas["Sheet"]["id"];
export type Question = Schemas["Question"];

const keptInDemo = new Map<string, Folder>();

type Change = (folder: Folder) => Folder;
type Kept = { saved: Folder; waiting: Change[] };

export function useFolder(person: Person, loaded: Folder) {
  const { demo, announce } = useApp();
  const isShown = useIsShown();
  const key = `${person.id}/${loaded.visit.id}`;
  const [kept, setKept] = useState<Kept>(() => ({ saved: (demo && keptInDemo.get(key)) || loaded, waiting: [] }));
  const [problem, setProblem] = useState<string | null>(null);
  const lastSaved = useRef(kept.saved);
  const queue = useRef(Promise.resolve());
  const folder = kept.waiting.reduce((now, apply) => apply(now), kept.saved);
  useEffect(() => {
    if (demo) keptInDemo.set(key, folder);
  }, [demo, key, folder]);

  function change(apply: Change, save: () => Promise<Folder>): Promise<boolean> {
    setProblem(null);
    if (demo) {
      setKept(({ saved }) => ({ saved: apply(saved), waiting: [] }));
      return Promise.resolve(true);
    }
    setKept(({ saved, waiting }) => ({ saved, waiting: [...waiting, apply] }));
    const attempt = queue.current.then(async () => {
      try {
        lastSaved.current = await save();
        return true;
      } catch (error) {
        const text = `The folder was not changed. ${messageOf(error)}`;
        if (isShown()) setProblem(text);
        else if (!isLocked(error)) announce(text, person.id);
        return false;
      } finally {
        setKept(({ waiting }) => ({ saved: lastSaved.current, waiting: waiting.filter((item) => item !== apply) }));
      }
    });
    queue.current = attempt.then(() => undefined);
    return attempt;
  }

  const visit = { person_id: person.id, visit_id: Number(loaded.visit.id) };

  return {
    folder,
    problem,
    pack: (sheet: SheetId, packed: boolean) =>
      change(
        (now) => ({ ...now, sheets: now.sheets.map((item) => (item.id === sheet ? { ...item, packed } : item)) }),
        () => send(api.PUT("/api/people/{person_id}/visits/{visit_id}/sheets/{sheet}", { params: { path: { ...visit, sheet } }, body: { packed } })),
      ),
    ask: (text: string) => {
      if (folder.questions.some((question) => question.text === text)) return Promise.resolve(true);
      const question = { id: -Date.now(), text };
      return change(
        (now) => ({ ...now, questions: [...now.questions, question], suggestions: now.suggestions.filter((item) => item !== text) }),
        () => send(api.POST("/api/people/{person_id}/visits/{visit_id}/questions", { params: { path: visit }, body: { text } })),
      );
    },
    drop: ({ id, text }: Question) => {
      const isIt = (question: Question) => (id > 0 ? question.id === id : question.text === text);
      return change(
        (now) => ({ ...now, questions: now.questions.filter((question) => !isIt(question)) }),
        async () => {
          const found = lastSaved.current.questions.find(isIt);
          if (found) await send(api.DELETE("/api/people/{person_id}/records/{table}/{record_id}", { params: { path: { person_id: person.id, table: "reminders", record_id: found.id } } }));
          return send(api.GET("/api/people/{person_id}/visits/{visit_id}", { params: { path: visit } }));
        },
      );
    },
  };
}

export type FolderState = ReturnType<typeof useFolder>;
