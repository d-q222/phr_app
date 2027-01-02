import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import type { RecordType } from "../api/client";
import { keepChangesHere } from "../api/tryout";
import { today } from "../format";
import { AI, ALEX, ANSWER, fakeApi, LOCKED, MEDICATIONS, openApp, refusal, type Sent } from "../test-app";
import { readyCount } from "./VisitFolder";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const MAYA = { ...ALEX, id: 3, name: "Maya Rivera", relationship: "Daughter" };
const MEDICINES = "/api/people/1/records/medications";
const HOME = "GET /api/people/1/home";
const INSIGHTS = "POST /api/people/1/insights";
const EMPTY = { has_records: true, medicines_now: 0, allergies: 0, folder: null, later_visits: [], left_questions: [], to_do: [], flags: [], changes: [], days: [] };
const REPORT = { groups: [], warning: null, disclaimer: "Not a diagnosis.", ai: null };
const pill = (id: number, name: string, more = {}) => ({ id, name, start_date: "2025-01-02", status: "Active", notes: "", ...more });
const field = (name: string, label: string, kind: "text" | "date" | "choice", options: string[] = []) => ({ name, label, kind, options, required: false, starts_today: false });
const REMINDERS: RecordType = { table: "reminders", title: "Reminders", singular: "reminder", order_by: "due_date", newest_first: false, fields: [{ ...field("title", "Reminder", "text"), required: true }, field("status", "Reminder status", "choice", ["Upcoming", "Completed"])] };
const ALLERGIES: RecordType = { table: "allergies", title: "Allergies", singular: "allergy", order_by: "allergen", newest_first: false, fields: [{ ...field("allergen", "Allergen", "text"), required: true }] };
const click = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
const changes = (sent: Sent[]) => sent.filter((call) => call.method !== "GET");

test.each(["#/99/medications", "#/1/nonsense", "#/nonsense"])("the address %s says there is no such page and shows no records", async (address) => {
  fakeApi({});
  openApp(address);
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no such page. Choose a person or a page from the menu.");
  expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
});

test("an address for nobody leads each person to their own Home", async () => {
  fakeApi({ "GET /api/people": [ALEX, MAYA] });
  openApp("#/99/medications");
  expect(await screen.findByRole("link", { name: "Maya Rivera" })).toHaveAttribute("href", "#/3/dashboard");
  expect(screen.getByRole("navigation", { name: "Pages for Alex Rivera" })).toBeInTheDocument();
});

test("the menu marks who and what is open, and only an inner page has a way back", async () => {
  fakeApi({ "GET /api/people": [ALEX, MAYA], "GET /api/people/3/records/medications": [], "GET /api/people/3/home": EMPTY });
  const marked = () => [...document.querySelectorAll("nav [aria-current]")].map((link) => link.textContent);
  openApp("#/3/medications");
  await screen.findByText(/Nothing recorded yet/);
  expect(marked()).toEqual(["Maya Rivera", "All records"]);
  expect(screen.getAllByRole("link", { name: "All records" })).toHaveLength(2);
  act(() => void (globalThis.location.hash = "#/3/all"));
  await screen.findByRole("heading", { name: "All records" });
  expect(marked()).toEqual(["Maya Rivera", "All records"]);
  expect(screen.getAllByRole("link", { name: "All records" })).toHaveLength(1);
  act(() => void (globalThis.location.hash = "#/family"));
  await screen.findByRole("heading", { name: "Profiles" });
  expect(marked()).toEqual(["Manage profiles"]);
});

test("each person keeps one color, in whatever order people are listed", async () => {
  const everyone = [5, 1, 3].map((id) => ({ ...ALEX, id, name: `Person ${id}` }));
  const colors = () => Object.fromEntries(screen.getAllByRole("link", { name: /^Person/ }).map((tab) => [tab.textContent, /person-\d/.exec(tab.className)?.[0]]));
  fakeApi({ "GET /api/people": everyone });
  const page = openApp("#/nonsense");
  await screen.findByRole("link", { name: "Person 1" });
  const first = colors();
  page.unmount();
  fakeApi({ "GET /api/people": everyone.toReversed() });
  openApp("#/nonsense");
  await screen.findByRole("link", { name: "Person 1" });
  expect(colors()).toEqual(first);
  expect(new Set(Object.values(first)).size).toBe(3);
});

test.each([
  ["Self", "You take 1 medicine"],
  [null, "You take 1 medicine"],
  ["Daughter", "Maya takes 1 medicine"],
])("medicines of someone kept as %s read: %s", async (relationship, title) => {
  fakeApi({ "GET /api/people": [{ ...MAYA, id: 1, relationship }], [`GET ${MEDICINES}`]: [pill(1, "Zinc", { end_date: today(), status: "" })], "GET /api/people/1/records/allergies": [] });
  openApp("#/1/medicines");
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(title);
  expect(screen.queryByRole("heading", { name: "Paused or stopped" })).toBeNull();
});

test("dark colors stay chosen the next time the app is opened", async () => {
  fakeApi({});
  const page = openApp("#/family");
  await userEvent.click(await screen.findByRole("button", { name: "Use dark colors" }));
  expect(document.documentElement.dataset.colors).toBe("dark");
  page.unmount();
  delete document.documentElement.dataset.colors;
  await import("../main");
  openApp("#/family");
  await userEvent.click(await screen.findByRole("button", { name: "Use bright colors" }));
  expect(document.documentElement.dataset.colors).toBe("bright");
  localStorage.clear();
});

test("a family with nothing opened by a password is not interrupted when the app is out of reach for a while", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  let works = true;
  const sent = fakeApi({ "GET /api/people": () => (works ? [ALEX, LOCKED] : refusal(503, "Busy")), [`GET ${MEDICINES}`]: [pill(7, "Lisinopril")] });
  openApp("#/1/medications");
  await screen.findByText("Lisinopril");
  works = false;
  await act(() => vi.advanceTimersByTimeAsync(40 * 60_000));
  expect(screen.getByText("Lisinopril")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(sent.filter((call) => call.path.startsWith("/api/people?") || call.path === "/api/people")).toHaveLength(1);
});

test("news from another window does not keep a profile open, and coming back after a while checks the lock at once", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  const sent = fakeApi({ "GET /api/people": [{ ...ALEX, has_password: true }], [`GET ${MEDICINES}`]: [pill(7, "Lisinopril")] });
  openApp("#/1/medications");
  await screen.findByText("Lisinopril");
  const checks = () => sent.filter((call) => call.path.startsWith("/api/people?")).map((call) => call.path.split("?")[1]);
  const other = new BroadcastChannel("people-changed");
  other.postMessage("people");
  await waitFor(() => expect(checks()).toEqual(["in_use=false"]));
  fireEvent.focus(globalThis.window);
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(checks()).toHaveLength(1);
  vi.setSystemTime(Date.now() + 5 * 60_000);
  fireEvent.focus(globalThis.window);
  await waitFor(() => expect(checks()).toEqual(["in_use=false", "in_use=false"]));
  other.close();
});

test("after a reminder is marked done the cursor stays on its row, and a click elsewhere is left alone", async () => {
  let status = "Upcoming";
  let people = [ALEX];
  const rows = () => [1, 2].map((id) => ({ id, title: `Task ${id}`, status: id === 2 ? status : "Upcoming" }));
  fakeApi({ "GET /api/people": () => people, "GET /api/record-types": [REMINDERS], "GET /api/people/1/records/reminders": rows, "PATCH /api/people/1/records/reminders/2": () => ((status = "Completed"), {}) });
  openApp("#/1/reminders");
  const edit = await screen.findByRole("button", { name: "Edit Task 2" });
  await userEvent.click(edit);
  await click("Cancel");
  expect(edit).toHaveFocus();
  await userEvent.click(screen.getAllByRole("button", { name: "Mark complete" })[1]!);
  await screen.findByText("Task 2 marked completed.");
  await waitFor(() => expect(screen.getByRole("button", { name: "Edit Task 2" })).toHaveFocus());
  await userEvent.click(document.body);
  expect(document.body).toHaveFocus();
  people = [ALEX, MAYA];
  const other = new BroadcastChannel("people-changed");
  other.postMessage("people");
  await screen.findByRole("link", { name: "Maya Rivera" });
  await act(() => Promise.resolve());
  expect(document.body).toHaveFocus();
  other.close();
});

test("the emergency card and the questions before a deletion close when asked to", async () => {
  fakeApi({ [`GET ${MEDICINES}`]: [pill(7, "Lisinopril")], "GET /api/people/1/emergency-snapshot": () => new Response("# Card") });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByRole("button", { name: "Emergency card" }));
  fireEvent(screen.getByRole("dialog"), new Event("close"));
  expect(screen.queryByText(/call your local emergency number now/)).toBeNull();
  await click("Edit Lisinopril, Jan 2, 2025");
  await click("Delete");
  await click("Keep it");
  expect(screen.queryByText(/It cannot be undone/)).toBeNull();
  expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
});

test("one day can be chosen alone, a half typed day waits, and any time drops the days", async () => {
  const sent = fakeApi({ [INSIGHTS]: REPORT });
  openApp("#/1/insights");
  const asked = () => sent.filter((call) => call.path.endsWith("/insights")).map((call) => call.body as { start: string | null; end: string | null }).map(({ start, end }) => [start, end]);
  const dates = await screen.findByLabelText("Dates");
  await userEvent.selectOptions(dates, "Choose dates");
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-02-01" } });
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-02-01" } });
  await waitFor(() => expect(asked().at(-1)).toEqual(["2026-02-01", "2026-02-01"]));
  expect(screen.queryByText("The last day is before the first.")).toBeNull();
  const last = screen.getByLabelText("To");
  Object.defineProperty(last, "validity", { value: { badInput: true }, configurable: true });
  fireEvent.keyUp(last, { key: "1" });
  expect(screen.getByText("Finish the dates to see the report.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Make an AI report" })).toBeDisabled();
  await userEvent.selectOptions(dates, "Any time");
  await waitFor(() => expect(asked().at(-1)).toEqual([null, null]));
});

test("two quick changes in the demo are both kept", async () => {
  keepChangesHere(false);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  const tasks = [1, 2].map((id) => ({ id, title: `Task ${id}`, due_date: "2026-01-01", status: "Upcoming", when: "ahead" }));
  const sent = fakeApi({ "GET /api/health": { status: "ok", demo: true }, [HOME]: { ...EMPTY, to_do: tasks }, "POST /api/try": () => held.then(() => ({})) });
  openApp("#/1/dashboard");
  await userEvent.click(await screen.findByRole("checkbox", { name: /Task 1/ }));
  await userEvent.click(screen.getByRole("checkbox", { name: /Task 2/ }));
  release();
  const tried = () => sent.filter((call) => call.path === "/api/try").map((call) => call.body as { changes: { path: string }[]; ask: { path: string } });
  await waitFor(() => expect(tried()).toHaveLength(2));
  expect(tried()[1]?.changes).toEqual([tried()[0]?.ask]);
  keepChangesHere(false);
});

test("questions put in a demo folder stay apart: each is kept once and taken out alone", async () => {
  const visit = { id: 77, title: "Checkup", provider: null, appointment_date: "2999-03-01", status: "Scheduled", notes: null };
  const folder = { visit, days_away: 40, since: "2026-09-01", since_last_visit: false, sheets: [], questions: [{ id: 1, text: "Is it safe?" }], suggestions: ["Why now?", "What next?"] };
  const sent = fakeApi({ "GET /api/health": { status: "ok", demo: true }, "GET /api/people/1/records/appointments": [visit], "GET /api/people/1/visits/77": folder });
  openApp("#/1/visits/77");
  const box = await screen.findByRole("textbox", { name: "Your own question" });
  const kept = () => screen.queryAllByRole("button", { name: /^Remove: / }).map((button) => button.getAttribute("aria-label")!.slice(8));
  await userEvent.type(box, "Does it hurt?{Enter}");
  expect(await screen.findByText("Added to the folder.")).toBeInTheDocument();
  expect(box).toHaveValue("");
  await userEvent.type(box, "Does it hurt?{Enter}");
  await click("Why now?");
  expect(kept()).toEqual(["Is it safe?", "Does it hurt?", "Why now?"]);
  expect(screen.getByRole("button", { name: "What next?" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Why now?" })).toBeNull();
  await click("Remove: Does it hurt?");
  expect(kept()).toEqual(["Is it safe?", "Why now?"]);
  await click("Remove: Is it safe?");
  expect(kept()).toEqual(["Why now?"]);
  expect(changes(sent)).toEqual([]);
});

const never = () => new Promise(() => {});
const press = async (name: string) => userEvent.click(await screen.findByRole("button", { name }));

test.each<[string, string, string, () => Promise<void>, string]>([
  ["Unlock profile", "#/2/medications", "POST /api/people/2/unlock", async () => userEvent.type(await screen.findByLabelText("Password"), "right"), "Unlock profile"],
  ["Save changes", "#/family", "PATCH /api/people/1", () => press("Edit"), "Save changes"],
  ["Save changes to a record", "#/1/medications", `POST ${MEDICINES}`, () => press("Add medication"), "Add medication"],
  ["Read the report", "#/1/files", "POST /api/people/1/read/lab-report", async () => userEvent.type(await screen.findByLabelText("Or paste the text of the report"), "LDL 106"), "Read the report"],
  ["Import labs", "#/1/files", "POST /api/people/1/import/labs", async () => void (await chooseFile("Labs CSV")), "Import labs"],
  ["Make an AI report", "#/1/insights", INSIGHTS, async () => void (await screen.findByText("Nothing is recorded for this.")), "Make an AI report"],
])("%s is sent once, however often it is pressed", async (_what, address, key, prepare, button) => {
  const sent = fakeApi({ "GET /api/people": [ALEX, LOCKED], [`GET ${MEDICINES}`]: [], [key]: ({ body }: Sent) => ((body as { use_ai?: boolean }).use_ai === false ? REPORT : never()) });
  openApp(address);
  await prepare();
  const before = changes(sent).length;
  const pressed = screen.getAllByRole("button", { name: button }).at(-1)!;
  await userEvent.click(pressed);
  expect(pressed).toBeDisabled();
  await userEvent.click(pressed);
  expect(changes(sent)).toHaveLength(before + 1);
});

test("a new record is saved with what its form showed", async () => {
  const sent = fakeApi({ [`GET ${MEDICINES}`]: [pill(7, "Iron", { status: null })], [`POST ${MEDICINES}`]: {} });
  openApp("#/1/medications");
  await press("Edit Iron, Jan 2, 2025");
  expect(within(screen.getByRole("dialog")).getByRole("combobox", { name: "Medication status" })).toHaveDisplayValue("Not recorded");
  await click("Cancel");
  await click("Add medication");
  const form = within(screen.getByRole("dialog"));
  expect(form.getByLabelText("Medication status")).toHaveDisplayValue("Active");
  expect(form.getByLabelText(/Medication name/)).not.toHaveAttribute("inputmode", "decimal");
  await userEvent.type(form.getByLabelText(/Medication name/), "Zinc");
  await userEvent.click(form.getByRole("button", { name: "Add medication" }));
  expect(await screen.findByText("Zinc added.")).toBeInTheDocument();
  expect(changes(sent)[0]?.body).toEqual({ name: "Zinc", start_date: today(), status: "Active", notes: "" });
});

test("an allergy is added from the medicines page, which says so only then", async () => {
  const sent = fakeApi({ "GET /api/record-types": [MEDICATIONS, ALLERGIES], [`GET ${MEDICINES}`]: [], "GET /api/people/1/records/allergies": [], "POST /api/people/1/records/allergies": {} });
  openApp("#/1/medicines");
  await press("Add an allergy");
  expect(screen.queryByRole("status")).toBeNull();
  await userEvent.type(screen.getByLabelText(/Allergen/), "Latex");
  await click("Add allergy");
  expect(await screen.findByRole("status")).toHaveTextContent("Latex added.");
  expect(changes(sent)[0]?.path).toBe("/api/people/1/records/allergies");
});

test("a list sorts from its menu, lowest first, and shows which way it goes", async () => {
  fakeApi({ [`GET ${MEDICINES}`]: [pill(1, "Vitamin B12"), pill(2, "Vitamin B2"), pill(3, "Zinc")] });
  openApp("#/1/medications");
  await userEvent.selectOptions(await screen.findByLabelText("Sort by"), "Medication name");
  const names = () => screen.getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("cell")[0]!.textContent);
  const arrows = () => [...screen.getByRole("columnheader", { name: "Medication name" }).querySelectorAll("path")].map((arrow) => arrow.classList.contains("on"));
  expect([names(), arrows()]).toEqual([["Vitamin B2", "Vitamin B12", "Zinc"], [true, false]]);
  await click("Reverse the order");
  expect([names(), arrows()]).toEqual([["Zinc", "Vitamin B12", "Vitamin B2"], [false, true]]);
  expect(screen.getAllByRole("columnheader").at(-1)).toHaveTextContent("Actions");
  expect(screen.queryByRole("button", { name: /^Show all/ })).toBeNull();
  expect(document.querySelector(".page-title .mark")).not.toBeNull();
});

test("a profile is added from the list, and a refusal is said once and in full", async () => {
  let answer: () => unknown = () => refusal(503, "The database is busy.");
  const sent = fakeApi({ "GET /api/people": [{ ...ALEX, date_of_birth: "1982-04-12", has_password: true }, MAYA], "POST /api/people": () => answer() });
  openApp("#/family");
  await press("Add a profile");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getAllByText("(required)")).toHaveLength(1);
  await userEvent.type(screen.getByLabelText("Name (required)"), "Sam");
  const protect = screen.getByLabelText("Protect this profile with a password");
  await userEvent.click(protect);
  expect(["New password", "New password again", "Password hint"].map((name) => screen.getByLabelText(name).getAttribute("autocomplete"))).toEqual(["new-password", "new-password", "off"]);
  await userEvent.click(protect);
  await click("Add profile");
  expect(await screen.findByRole("alert")).toHaveTextContent(/^The database is busy\.$/);
  answer = () => refusal(422, [{ field: "name", message: "This name is taken." }]);
  await click("Add profile");
  expect(await screen.findByText("This name is taken.")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
  answer = () => MAYA;
  await click("Add profile");
  expect(await screen.findByText("Profile added.")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).toBeNull();
  const added = { name: "Sam", password: null };
  expect(changes(sent).map((call) => call.body)).toEqual([added, added, added]);
  const said = (name: string) => screen.getByRole("listitem", { name }).querySelector("p")!.textContent;
  expect([said("Alex Rivera"), said("Maya Rivera")]).toEqual(["Self. Born Apr 12, 1982. Has a password", "Daughter"]);
});

test("the demo's family cannot be changed, and the first screen has nothing to cancel", async () => {
  fakeApi({ "GET /api/health": { status: "ok", demo: true } });
  const page = openApp("#/family");
  await screen.findByText(/Profiles cannot be changed/);
  expect(within(screen.getByRole("main")).queryAllByRole("button")).toEqual([]);
  page.unmount();
  fakeApi({ "GET /api/people": [] });
  openApp("");
  await screen.findByRole("heading", { name: "Welcome" });
  expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
});

const chooseFile = async (title: string, name = "file.csv") => {
  const group = within(await screen.findByRole("group", { name: title }));
  expect(group.getAllByRole("button").at(-1)).toBeDisabled();
  await userEvent.upload(group.getByLabelText("Choose a file"), new File(["x"], name));
  return group;
};

test("replacing everything can be called off, and the question goes once it is answered", async () => {
  const sent = fakeApi({ "POST /api/import/backup": refusal(422, "This is not a backup.") });
  openApp("#/1/files");
  const group = await chooseFile("JSON backup", "file.json");
  expect(screen.queryByText(/Unlock every locked profile first/)).toBeNull();
  await userEvent.click(group.getByLabelText("Replace everything already here"));
  await userEvent.click(group.getByRole("button", { name: "Restore backup" }));
  fireEvent(screen.getByRole("dialog"), new Event("close"));
  expect(screen.queryByText(/Anything not in the file is lost/)).toBeNull();
  await userEvent.click(group.getByRole("button", { name: "Restore backup" }));
  await click("Keep my records");
  expect(screen.queryByText(/Anything not in the file is lost/)).toBeNull();
  expect(changes(sent)).toEqual([]);
  await userEvent.click(group.getByRole("button", { name: "Restore backup" }));
  await click("Delete everything and import");
  expect(await group.findByRole("alert")).toHaveTextContent("The import failed. This is not a backup.");
  expect(screen.queryByText(/Anything not in the file is lost/)).toBeNull();
});

test("with somebody locked nothing can be set to replace everything, and only spreadsheets have a sample", async () => {
  fakeApi({ "GET /api/people": [ALEX, LOCKED] });
  openApp("#/1/files");
  for (const box of await screen.findAllByLabelText("Replace everything already here")) expect(box).toBeDisabled();
  expect(screen.getAllByRole("link", { name: /^Download sample/ }).map((link) => link.getAttribute("href"))).toEqual(["/api/samples/labs", "/api/samples/wearables"]);
});

test("an import that fails after its page was left, or because of a lock, still says so", async () => {
  let fail: (answer: Response) => void = () => {};
  let people = [{ ...ALEX, has_password: true }];
  fakeApi({ "GET /api/people": () => people, "GET /api/people/1/records/medications": [], "POST /api/people/1/import/labs": () => new Promise((resolve) => (fail = resolve)) });
  openApp("#/1/files");
  const start = async () => userEvent.click((await chooseFile("Labs CSV")).getByRole("button", { name: "Import labs" }));
  await start();
  act(() => void (globalThis.location.hash = "#/1/medications"));
  await screen.findByText(/Nothing recorded yet/);
  await act(async () => fail(refusal(422, "Bad file.")));
  expect(await screen.findByText("The import failed. Bad file.")).toBeInTheDocument();
  await click("Close this message");
  act(() => void (globalThis.location.hash = "#/1/files"));
  await start();
  people = [{ ...LOCKED, id: 1 }];
  await act(async () => fail(refusal(423, "This profile is locked")));
  expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  expect(screen.getByText(/Profile 1 locked before a change was saved/)).toBeInTheDocument();
});

test("when the app cannot be reached, an import is not called failed", async () => {
  fakeApi({});
  openApp("#/1/files");
  const group = await chooseFile("Labs CSV");
  await userEvent.click(group.getByRole("button", { name: "Import labs" }));
  expect(await group.findByRole("alert")).toHaveTextContent(/^The import may have worked\. .* The app could not be reached\./);
});

test("the app says only what it knows about its AI", async () => {
  let answer = { ...ANSWER, sources: [] as typeof ANSWER.sources };
  fakeApi({ "POST /api/people/1/chat": () => answer });
  const page = openApp("#/1/chat");
  const ask = () => press("What are my allergies?");
  await screen.findByLabelText("Your question");
  expect(screen.queryByText(/Until then the app writes each answer/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Clear chat" })).toBeNull();
  await ask();
  await screen.findByText(ANSWER.text);
  expect(screen.queryByText(/Records used/)).toBeNull();
  page.unmount();
  answer = { ...ANSWER, problem: "The model stopped early." };
  fakeApi({ "GET /api/ai": { ...AI, problem: "No model is running." }, "POST /api/people/1/chat": () => answer });
  openApp("#/1/chat");
  await ask();
  expect(await screen.findByText("The model stopped early.")).toBeInTheDocument();
  expect(screen.getByText(/^No model is running\. Until then the app writes each answer/)).toBeInTheDocument();
});

test("a pasted report names no pages, and blank text cannot be read", async () => {
  fakeApi({ "POST /api/people/1/read/lab-report": { patient: "Alex", collected: "2026-01-01", rows: [], unread: [] } });
  openApp("#/1/files");
  const box = await screen.findByLabelText("Or paste the text of the report");
  expect(screen.getByRole("button", { name: "Read the report" })).toBeDisabled();
  await userEvent.type(box, "  LDL");
  await click("Read the report");
  expect(await screen.findByText("The report is for Alex.")).toBeInTheDocument();
  expect(screen.queryByText(/could not be read/)).toBeNull();
});

test("a provider summary starts with everything in it", async () => {
  const sent = fakeApi({ "GET /api/people/1/provider-summary": () => new Response("# Summary") });
  openApp("#/1/provider-summary");
  await screen.findByRole("heading", { name: "Summary" });
  expect(sent.find((call) => call.path.includes("provider-summary"))?.path).toBe("/api/people/1/provider-summary?labs=true&timeline=true&wearables=true");
});

test("only real use keeps a profile open: a key or a touch counts, a window left alone does not", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  const sent = fakeApi({ "GET /api/people": [{ ...ALEX, has_password: true }], [`GET ${MEDICINES}`]: [pill(7, "Lisinopril")] });
  openApp("#/1/medications");
  await screen.findByText("Lisinopril");
  const minute = async () => {
    const before = sent.length;
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    return sent.slice(before).filter((call) => call.path.startsWith("/api/people?")).map((call) => call.path.split("?")[1]);
  };
  expect(await minute()).toEqual(["in_use=false"]);
  for (const use of ["pointerDown", "keyDown", "wheel"] as const) {
    await act(() => vi.advanceTimersByTimeAsync(1000));
    fireEvent[use](document.body);
    expect(await minute()).toEqual(["in_use=true", "in_use=false"]);
    expect(await minute()).toEqual(["in_use=false"]);
  }
});

test("coming back to the keyboard after a quiet while tells the app at once", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  const sent = fakeApi({ "GET /api/people": [{ ...ALEX, has_password: true }], [`GET ${MEDICINES}`]: [pill(7, "Lisinopril")] });
  openApp("#/1/medications");
  await screen.findByText("Lisinopril");
  await act(() => vi.advanceTimersByTimeAsync(5 * 60_000 + 1000));
  const before = sent.length;
  fireEvent.keyDown(document.body);
  fireEvent.keyDown(document.body);
  await waitFor(() => expect(sent.slice(before).map((call) => call.path)).toEqual(["/api/people?in_use=true"]));
});

test("adding a profile counts as using the app", async () => {
  const sent = fakeApi({ "GET /api/people": [ALEX], "POST /api/people": MAYA });
  openApp("#/family");
  await press("Add a profile");
  await userEvent.type(screen.getByLabelText("Name (required)"), "Maya Rivera");
  await click("Add profile");
  await waitFor(() => expect(sent.at(-1)?.path).toBe("/api/people?in_use=true"));
});

test("while everything is being replaced no old page shows, even when an older answer comes in late", async () => {
  const waiting: ((people: unknown) => void)[] = [];
  let holds = false;
  fakeApi({ "GET /api/people": () => (holds ? new Promise((resolve) => waiting.push(resolve)) : [ALEX]), [`GET ${MEDICINES}`]: [pill(7, "Lisinopril")] });
  openApp("#/1/medications");
  await screen.findByText("Lisinopril");
  holds = true;
  const other = new BroadcastChannel("people-changed");
  other.postMessage("people");
  await waitFor(() => expect(waiting).toHaveLength(1));
  other.postMessage("replaced");
  await waitFor(() => expect(waiting).toHaveLength(2));
  expect(screen.queryByText("Lisinopril")).toBeNull();
  await act(async () => waiting[0]!([ALEX]));
  expect(screen.getByText("Loading")).toBeInTheDocument();
  expect(screen.queryByText("Lisinopril")).toBeNull();
  await act(async () => waiting[1]!([{ ...ALEX, name: "Alex Restored" }]));
  expect(await screen.findByRole("link", { name: "Alex Restored" })).toBeInTheDocument();
  other.close();
});

test("what is ready in a folder is each sheet marked ready, and the questions once there is one", () => {
  const folder = (packed: boolean[], questions: number) => ({ sheets: packed.map((isPacked) => ({ packed: isPacked })), questions: Array.from({ length: questions }) }) as never;
  expect([folder([], 0), folder([true, false], 0), folder([true, false], 1), folder([true, true], 3)].map(readyCount)).toEqual([0, 1, 2, 3]);
});
