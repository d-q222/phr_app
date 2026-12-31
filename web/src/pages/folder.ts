import { useEffect, useState } from "react";
import { api, send, type Person, type Schemas } from "../api/client";
import { useApp } from "../people";
import { isLocked, messageOf, useIsShown } from "../ui";

export type Folder = Schemas["Folder"];
export type SheetId = Schemas["Sheet"]["id"];
export type Question = Schemas["Question"];

const keptInDemo = new Map<string, Folder>();

export function useFolder(person: Person, loaded: Folder) {
  const { demo, announce } = useApp();
  const isShown = useIsShown();
  const key = `${person.id}/${loaded.visit.id}`;
  const [folder, setFolder] = useState(() => (demo && keptInDemo.get(key)) || loaded);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (demo) keptInDemo.set(key, folder);
  }, [demo, key, folder]);

  async function change(expected: Folder, save: () => Promise<Folder | void>): Promise<boolean> {
    const before = folder;
    setProblem(null);
    setFolder(expected);
    if (demo) return true;
    try {
      const saved = await save();
      if (saved) setFolder(saved);
      return true;
    } catch (error) {
      setFolder(before);
      const text = `The folder was not changed. ${messageOf(error)}`;
      if (isShown()) setProblem(text);
      else if (!isLocked(error)) announce(text, person.id);
      return false;
    }
  }

  const visit = { person_id: person.id, visit_id: Number(loaded.visit.id) };

  return {
    folder,
    problem,
    pack: (sheet: SheetId, packed: boolean) =>
      change({ ...folder, sheets: folder.sheets.map((item) => (item.id === sheet ? { ...item, packed } : item)) }, () =>
        send(api.PUT("/api/people/{person_id}/visits/{visit_id}/sheets/{sheet}", { params: { path: { ...visit, sheet } }, body: { packed } })),
      ),
    ask: (text: string) => {
      if (folder.questions.some((question) => question.text === text)) return Promise.resolve(true);
      return change(
        { ...folder, questions: [...folder.questions, { id: -Date.now(), text }], suggestions: folder.suggestions.filter((item) => item !== text) },
        () => send(api.POST("/api/people/{person_id}/visits/{visit_id}/questions", { params: { path: visit }, body: { text } })),
      );
    },
    drop: (question: Question) =>
      change({ ...folder, questions: folder.questions.filter((item) => item.id !== question.id) }, async () => {
        await send(
          api.DELETE("/api/people/{person_id}/records/{table}/{record_id}", { params: { path: { person_id: person.id, table: "reminders", record_id: question.id } } }),
        );
        return send(api.GET("/api/people/{person_id}/visits/{visit_id}", { params: { path: visit } }));
      }),
  };
}

export type FolderState = ReturnType<typeof useFolder>;
