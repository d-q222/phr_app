import { always, eventually } from "@antithesishq/bombadil";
import { isAction } from "@antithesishq/bombadil/actions";
import { actions, extract, weighted } from "@antithesishq/bombadil/browser";
import { clicks as everyClick, hovers, inputs, navigation, scroll, viewports } from "@antithesishq/bombadil/browser/defaults/actions";
import sample from "../sample_test_data.json" with { type: "json" };

export { noConsoleErrors, noHttpErrorCodes, noUncaughtExceptions, noUnhandledPromiseRejections } from "@antithesishq/bombadil/browser/defaults/properties";

type Row = { person_id: number };
const PEOPLE = sample.tables.people.map((person) => person.id);
const rowsOf = (person: number) => Object.values(sample.tables).map((rows) => (rows as Partial<Row>[]).filter((row) => row.person_id === person));
const { medications, lab_results, health_entries, appointments } = sample.tables;
const NAMES = [...medications.map((row) => [row.person_id, row.name] as const), ...lab_results.map((row) => [row.person_id, row.test_name] as const), ...health_entries.map((row) => [row.person_id, row.title] as const), ...appointments.map((row) => [row.person_id, row.title] as const)];
const ONLY_THEIRS = PEOPLE.map((person) => {
  const others = JSON.stringify(PEOPLE.filter((other) => other !== person).map(rowsOf));
  return { person, words: NAMES.filter(([owner, words]) => owner === person && !others.includes(words)).map(([, words]) => words) };
});

const page = extract((state) => {
  const content = state.document.querySelector<HTMLElement>("#content");
  const text = content?.innerText ?? "";
  const open = Number(/^#\/(\d+)\//.exec(state.window.location.hash)?.[1]);
  const root = state.document.documentElement;
  return {
    isReady: content !== null && text.trim().length > 0,
    isLoading: [...state.document.querySelectorAll("main p")].some((item) => item.textContent === "Loading"),
    tooWide: root.scrollWidth - root.clientWidth,
    leaked: open ? (ONLY_THEIRS.filter(({ person }) => person !== open).flatMap(({ words }) => words).find((words) => text.includes(words)) ?? null) : null,
    broken: /\bundefined\b|\[object Object\]|\bInvalid Date\b/.exec(text)?.[0] ?? null,
  };
});

const isSettled = () => page.current.isReady && !page.current.isLoading;

export const everyPageFitsTheScreen = always(() => page.current.tooWide <= 1);
export const nobodySeesAnotherPersonsRecords = always(() => page.current.leaked === null);
export const noBrokenWords = always(() => page.current.broken === null);
export const everyPageFinishesLoading = always(eventually(isSettled).within(10, "seconds"));

const ENDS_THE_RUN = /delete|password|replace everything|add profile/i;
const clicks = everyClick.filter((action) => !(isAction(action, "Click") && ENDS_THE_RUN.test(`${action.Click.fingerprint.accessibleName} ${action.Click.fingerprint.textContent}`)));

export const waitWhileLoading = actions(() => (isSettled() ? [] : ["Wait"]));
export const everything = weighted([
  [100, clicks],
  [60, inputs],
  [20, scroll],
  [10, hovers],
  [10, navigation],
  [2, viewports],
]).when(isSettled);
