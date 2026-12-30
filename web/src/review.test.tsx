// What an independent review of the web client found, one test each.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { firstLatest, periodLabel, timeOf, trendPoints, valueRanges } from "./charts/data";
import { formatDate, isFlagged } from "./format";
import { Report } from "./Report";
import { ALEX, fakeApi, openApp, refusal } from "./test-app";

const MAYA = { ...ALEX, id: 2, name: "Maya Rivera", has_password: true };
const RECORDS = "/api/people/1/records/medications";
const DRUG = { id: 7, name: "Lisinopril", start_date: "2025-01-02", status: "Active", notes: "" };
const OTHER = { ...DRUG, id: 8, name: "Metformin" };

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** jsdom has no half typed dates, so say what a browser would. */
function halfTyped(label: string) {
  const input = screen.getByLabelText(label);
  Object.defineProperty(input, "validity", { value: { badInput: true } });
  return input;
}

test("pages about nobody lead back to the person who was open", async () => {
  fakeApi({ "GET /api/people": [ALEX, MAYA], "GET /api/people/2/records/medications": [] });
  openApp("#/2/medications");
  await userEvent.click(await screen.findByRole("link", { name: "AI settings" }));
  expect(await screen.findByText("For Maya Rivera")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: "Medications" }));
  expect(globalThis.location.hash).toBe("#/2/medications");
});

test("a dialog about someone closes when their profile locks", async () => {
  let locked = false;
  fakeApi({
    "GET /api/people": () => [ALEX, locked ? { id: 2, name: "Protected profile", has_password: true, locked: true } : { ...MAYA, notes: "private words" }],
    "PATCH /api/people/2": () => ((locked = true), refusal(423, "This profile is locked")),
  });
  openApp("#/family");
  await userEvent.click(within(await screen.findByRole("listitem", { name: "Maya Rivera" })).getByRole("button", { name: "Edit" }));
  expect(screen.getByDisplayValue("private words")).toBeInTheDocument();
  await userEvent.click(screen.getByText("Save changes"));
  await waitFor(() => expect(screen.queryByDisplayValue("private words")).toBeNull());
  expect(document.body).not.toHaveTextContent("Maya");
});

test("a half typed date is never saved as blank", async () => {
  const sent = fakeApi({ [`GET ${RECORDS}`]: [DRUG] });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Lisinopril/ }));
  fireEvent.change(halfTyped("Start date"), { target: { value: "" } });
  await userEvent.click(screen.getByText("Save changes"));
  expect(screen.getByLabelText("Start date")).toHaveAccessibleDescription("Finish this date, or clear all of it.");
  expect(sent.some((call) => call.method === "PATCH")).toBe(false);
});

test("a birth date gets the same check, and a two digit year is not year 26", async () => {
  const sent = fakeApi({ "GET /api/people": [] });
  openApp("");
  await userEvent.type(await screen.findByLabelText(/^Name/), "Sam");
  fireEvent.change(screen.getByLabelText("Date of birth"), { target: { value: "0026-03-01" } });
  await userEvent.click(screen.getByText("Add profile"));
  expect(screen.getByLabelText("Date of birth")).toHaveAccessibleDescription("Write the year with four digits.");
  expect(sent.some((call) => call.method === "POST")).toBe(false);
});

test("an evening reading stays in the evening", () => {
  expect(formatDate("2026-12-29 08:05 PM")).toBe("Dec 29, 2026 08:05 PM");
  expect(formatDate("2026-12-29 7:15 am fasting")).toBe("Dec 29, 2026 7:15 am fasting");
  expect(formatDate("2026-12-29T08:05:00-05:00")).toBe("Dec 29, 2026 08:05");
  expect(formatDate("2026-12-29T00:00:00")).toBe("Dec 29, 2026");
  const hour = (time: string) => (timeOf(`2026-12-29 ${time}`)! - timeOf("2026-12-29")!) / 3_600_000;
  expect([hour("08:30 PM"), hour("12:00 am"), hour("12:00 PM"), hour("7:15 am fasting"), hour("09:00"), hour("25:00")]).toEqual([20.5, 0, 12, 7.25, 9, 0]);
});

test("a slow save closes only its own form", async () => {
  let release = () => {};
  const slow = new Promise<void>((resolve) => (release = resolve));
  fakeApi({ [`GET ${RECORDS}`]: [DRUG, OTHER], [`PATCH ${RECORDS}/7`]: DRUG });
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (request: Request) => {
    if (request.method === "PATCH") await slow;
    return answer(request);
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Lisinopril/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "a");
  await userEvent.click(screen.getByText("Save changes"));
  await userEvent.click(screen.getByText("Cancel"));
  await userEvent.click(screen.getByRole("button", { name: /Edit Metformin/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "half a thought");
  release();
  expect(await screen.findByText("Changes saved.")).toBeInTheDocument();
  expect(screen.getByLabelText("Notes")).toHaveValue("half a thought");
});

test("a save that fails after its form was closed still says so", async () => {
  let release = () => {};
  const slow = new Promise<void>((resolve) => (release = resolve));
  fakeApi({ [`GET ${RECORDS}`]: [DRUG], [`PATCH ${RECORDS}/7`]: refusal(503, "The database is busy. Try again.") });
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (request: Request) => {
    if (request.method === "PATCH") await slow;
    return answer(request);
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Lisinopril/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "a");
  await userEvent.click(screen.getByText("Save changes"));
  await userEvent.click(screen.getByText("Cancel"));
  release();
  expect(await screen.findByRole("alert")).toHaveTextContent("Lisinopril may not have been saved. The database is busy. Try again.");
});

test("a failed check in the background keeps what is being typed, until the page has been quiet too long", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  let works = true;
  const sent = fakeApi({ "GET /api/people": () => (works ? [{ ...ALEX, has_password: true }] : refusal(503, "Busy")), [`GET ${RECORDS}`]: [DRUG] });
  openApp("#/1/medications");
  fireEvent.click(await screen.findByRole("button", { name: "Add medication" }));
  works = false;
  const minutes = (count: number) => act(() => vi.advanceTimersByTimeAsync(count * 60_000));
  await minutes(1.5);
  fireEvent.keyDown(document.body);
  fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "still here" } });
  await minutes(1);
  expect(screen.getByLabelText("Notes")).toHaveValue("still here");
  // Only looking does not count as use, or a second tab would hold the profile open for ever.
  const checks = sent.filter((call) => call.path.startsWith("/api/people?")).map((call) => call.path.endsWith("in_use=true"));
  expect(checks).toEqual([false, true, false]);
  await minutes(16);
  expect(screen.getByRole("alert")).toHaveTextContent("Records could not be loaded.");
});

test("another tab's change is seen at once", async () => {
  let people = [ALEX];
  fakeApi({ "GET /api/people": () => people, [`GET ${RECORDS}`]: [DRUG] });
  openApp("#/1/medications");
  await screen.findByText("Lisinopril");
  people = [{ ...ALEX, name: "Nora" }];
  const other = new BroadcastChannel("people-changed");
  other.postMessage(null);
  expect(await screen.findByRole("link", { name: "Nora" })).toBeInTheDocument();
  other.close();
});

test("an older list of people never undoes a newer one", async () => {
  const waiting: Array<() => void> = [];
  let calls = 0;
  fakeApi({ "GET /api/people": () => (calls++, calls === 2 ? [MAYA] : [{ ...MAYA, name: "Protected profile", locked: true }]) });
  const answer = globalThis.fetch;
  openApp("#/family");
  await screen.findByRole("heading", { name: "Profiles" });
  vi.stubGlobal("fetch", async (request: Request) => {
    const reply = await answer(request);
    if (calls === 2) await new Promise<void>((resolve) => waiting.push(resolve));
    return reply;
  });
  const other = new BroadcastChannel("people-changed");
  other.postMessage(null);
  await waitFor(() => expect(calls).toBe(2));
  other.postMessage(null);
  await waitFor(() => expect(calls).toBe(3));
  waiting.forEach((release) => release());
  await new Promise((resolve) => setTimeout(resolve, 30));
  expect(document.body).not.toHaveTextContent("Maya");
  other.close();
});

test("periods, means and changes are right for small and scattered results", () => {
  expect(periodLabel(Date.UTC(2024, 5, 20), "quarter")).toBe("Apr to Jun 2024");
  expect(periodLabel(Date.UTC(2024, 10, 3), "quarter")).toBe("Oct to Dec 2024");
  const labs = [0.004, 0.006].map((numeric_value, index) => ({ id: index, test_name: "TSH", lab_date: `2026-01-0${index + 1}`, numeric_value }));
  const points = trendPoints({ lab_results: labs });
  expect(valueRanges(points, "month")[0]).toMatchObject({ minimum: 0.004, average: 0.005, maximum: 0.006 });
  expect(firstLatest(points)[0]!.change).toBe(0.002);
});

test("a very small mean stays inside its range", () => {
  const labs = [5e-7, 7e-7].map((numeric_value, index) => ({ id: index, test_name: "X", lab_date: `2026-01-0${index + 1}`, numeric_value }));
  expect(valueRanges(trendPoints({ lab_results: labs }), "month")[0]!.average).toBeCloseTo(6e-7, 12);
  const zero = [0.1, 0.2, -0.3].map((numeric_value, index) => ({ id: index, test_name: "X", lab_date: `2026-01-0${index + 1}`, numeric_value }));
  expect(valueRanges(trendPoints({ lab_results: zero }), "month")[0]!.average).toBe(0);
});

/** Hold one kind of request until it is released. */
function slowly(method: string) {
  let release = () => {};
  const wait = new Promise<void>((resolve) => (release = resolve));
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (input: Request | string, init?: RequestInit) => {
    if ((typeof input === "string" ? init?.method : input.method) === method) await wait;
    return answer(input as Request, init);
  });
  return () => release();
}

test("after another tab replaces everything, no page goes on with old records", async () => {
  let rows = [{ ...DRUG, id: 1, name: "Aspirin" }];
  fakeApi({ [`GET ${RECORDS}`]: () => rows });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Aspirin/ }));
  rows = [{ ...DRUG, id: 1, name: "Warfarin" }];
  const other = new BroadcastChannel("people-changed");
  other.postMessage("replaced");
  expect(await screen.findByRole("button", { name: /Edit Warfarin/ })).toBeInTheDocument();
  expect(document.querySelector("dialog")).toBeNull();
  expect(screen.getByText(/Everything was replaced from a backup in another window/)).toBeInTheDocument();
  other.close();
});

test("a new name in another tab keeps what is being typed here", async () => {
  let people = [ALEX];
  fakeApi({ "GET /api/people": () => people, [`GET ${RECORDS}`]: [DRUG] });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: "Add medication" }));
  await userEvent.type(screen.getByLabelText("Notes"), "typed");
  people = [{ ...ALEX, name: "Alexandra" }];
  const other = new BroadcastChannel("people-changed");
  other.postMessage("people");
  expect(await screen.findByRole("link", { name: "Alexandra", hidden: true })).toBeInTheDocument();
  expect(screen.getByLabelText("Notes")).toHaveValue("typed");
  other.close();
});

test("a save the lock refused says what happened, without naming anyone", async () => {
  let locked = false;
  fakeApi({
    "GET /api/people": () => [{ ...ALEX, has_password: true, locked, name: locked ? "Protected profile" : ALEX.name }],
    [`GET ${RECORDS}`]: [DRUG],
    [`PATCH ${RECORDS}/7`]: () => ((locked = true), refusal(423, "This profile is locked")),
  });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Lisinopril/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "a");
  await userEvent.click(screen.getByText("Save changes"));
  expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  expect(screen.getByText(/Profile 1 locked before a change was saved/)).toBeInTheDocument();
  expect(document.body).not.toHaveTextContent(/Alex|Lisinopril/);
});

test("a late result says whose it is, and goes when that person locks", async () => {
  let locked = false;
  fakeApi({
    "GET /api/people": () => [locked ? { id: 1, name: "Protected profile", has_password: true, locked } : ALEX, MAYA],
    "GET /api/people/2/records/medications": [],
    [`GET ${RECORDS}`]: [DRUG],
    [`PATCH ${RECORDS}/7`]: refusal(500, "x"),
  });
  const release = slowly("PATCH");
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Lisinopril/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "a");
  await userEvent.click(screen.getByText("Save changes"));
  act(() => void (globalThis.location.hash = "#/2/medications"));
  await screen.findByText(/Nothing recorded yet/);
  release();
  expect(await screen.findByText("For Alex Rivera")).toBeInTheDocument();
  locked = true;
  const other = new BroadcastChannel("people-changed");
  other.postMessage("people");
  await waitFor(() => expect(screen.queryByText("For Alex Rivera")).toBeNull());
  expect(document.body).not.toHaveTextContent("Lisinopril");
  other.close();
});

test("the first address names a person, so a lock cannot swap in somebody else", async () => {
  let people = [ALEX, MAYA];
  fakeApi({ "GET /api/people": () => people, "GET /api/people/1/dashboard": refusal(423, "This profile is locked") });
  openApp("");
  await waitFor(() => expect(globalThis.location.hash).toBe("#/1/dashboard"));
  people = [MAYA, { id: 1, name: "Protected profile", has_password: true, locked: true, relationship: null }] as typeof people;
  const other = new BroadcastChannel("people-changed");
  other.postMessage("people");
  expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  other.close();
});

test("a delete dialog closed by a lock does not come back by itself", async () => {
  let locked = false;
  fakeApi({ "GET /api/people": () => [ALEX, locked ? { id: 2, name: "Protected profile", has_password: true, locked } : MAYA] });
  openApp("#/family");
  await userEvent.click(within(await screen.findByRole("listitem", { name: "Maya Rivera" })).getByRole("button", { name: "Delete" }));
  const other = new BroadcastChannel("people-changed");
  locked = true;
  other.postMessage("people");
  await waitFor(() => expect(document.querySelector("dialog")).toBeNull());
  locked = false;
  other.postMessage("people");
  await screen.findByRole("listitem", { name: "Maya Rivera" });
  expect(document.querySelector("dialog")).toBeNull();
  other.close();
});

test("focus stays on the page when the button in use leaves with its record", async () => {
  let rows = [DRUG];
  fakeApi({ [`GET ${RECORDS}`]: () => rows, [`DELETE ${RECORDS}/7`]: () => ((rows = []), undefined) });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Lisinopril/ }));
  await userEvent.click(screen.getByText("Delete"));
  await userEvent.click(screen.getByText("Yes, delete it"));
  await screen.findByText(/Nothing recorded yet/);
  await waitFor(() => expect(document.getElementById("content")).toHaveFocus());
});

test("after a save focus is on the same row, and after a delete on the row that took its place", async () => {
  let rows = [DRUG, OTHER, { ...DRUG, id: 9, name: "Warfarin" }];
  fakeApi({ [`GET ${RECORDS}`]: () => rows, [`PATCH ${RECORDS}/8`]: OTHER, [`DELETE ${RECORDS}/8`]: () => ((rows = rows.filter((row) => row.id !== 8)), undefined) });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: /Edit Metformin/ }));
  await userEvent.type(screen.getByLabelText("Notes"), "a{Tab}");
  await userEvent.click(screen.getByText("Save changes"));
  await screen.findByText("Changes saved.");
  expect(screen.getByRole("button", { name: /Edit Metformin/ })).toHaveFocus();
  await userEvent.click(screen.getByRole("button", { name: /Edit Metformin/ }));
  await userEvent.click(screen.getByText("Delete"));
  await userEvent.click(screen.getByText("Yes, delete it"));
  await waitFor(() => expect(screen.getByRole("button", { name: /Edit Warfarin/ })).toHaveFocus());
});

test("an import with no answer is not called failed", async () => {
  fakeApi({ "POST /api/people/1/import/labs": refusal(500, undefined) });
  openApp("#/1/files");
  const group = within(await screen.findByRole("group", { name: "Labs CSV" }));
  await userEvent.upload(group.getByLabelText(/Choose a file/), new File(["test_name"], "labs.csv", { type: "text/csv" }));
  await userEvent.click(group.getByRole("button", { name: "Import labs" }));
  expect(await group.findByRole("alert")).toHaveTextContent("The import may have worked. Look at the records before you import this file again.");
});

test("focus goes back to the button that opened a form", async () => {
  fakeApi({ [`GET ${RECORDS}`]: [DRUG] });
  openApp("#/1/medications");
  const edit = await screen.findByRole("button", { name: /Edit Lisinopril/ });
  await userEvent.click(edit);
  await userEvent.click(screen.getByText("Cancel"));
  expect(edit).toHaveFocus();
});

test("a refused export says so, and an allowed one is saved under its own name", async () => {
  let locked = true;
  const saved: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
  Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} });
  fakeApi({
    "GET /api/people/1/export/backup": () =>
      locked ? refusal(503, "The database is busy. Try again.") : new Response("{}", { headers: { "content-disposition": 'attachment; filename="phr_backup.json"' } }),
  });
  openApp("#/1/files");
  const link = await screen.findByRole("link", { name: "Export JSON backup for Alex Rivera" });
  await userEvent.click(link);
  expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was exported. The database is busy. Try again.");
  locked = false;
  await userEvent.click(link);
  await waitFor(() => expect(saved).toEqual(["phr_backup.json"]));
  vi.restoreAllMocks();
});

test("bracketed notes and unusual flags are not lost", () => {
  render(<Report>{"- Metoprolol [ER](succinate) 25 mg\n\n[Latex]: rash\n\n[a link](http://x.example)"}</Report>);
  expect(document.body).toHaveTextContent("Metoprolol [ER](succinate) 25 mg");
  expect(document.body).toHaveTextContent("[Latex]: rash");
  expect(document.querySelector("a")).toBeNull();
  expect(["H", "HH", "high", "Critical"].every(isFlagged)).toBe(true);
  expect(["", null, "Normal", "N", "unknown"].some(isFlagged)).toBe(false);
});

