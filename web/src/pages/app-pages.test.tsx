import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { daysBefore, today } from "../format";
import { AI, ALEX, ANSWER, fakeApi, LOCKED, MEDICATIONS, openApp, refusal, type Sent } from "../test-app";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const HOME = "GET /api/people/1/home";
const SUMMARY = "GET /api/people/1/provider-summary";
const CHAT = "POST /api/people/1/chat";
const INSIGHTS = "POST /api/people/1/insights";
const text = (body: string) => new Response(body, { headers: { "content-type": "text/plain" } });
const posts = (sent: Sent[], part: string) => sent.filter((call) => call.method !== "GET" && call.path.includes(part));
const click = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));

test("a home page or summary that fails never reads as none", async () => {
  fakeApi({ [HOME]: refusal(500, "broken"), [SUMMARY]: refusal(503, "The database is busy. Try again.") });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("alert")).toHaveTextContent("This does not mean there are none");
  expect(screen.queryByText(/No visit|Nothing/)).toBeNull();
  globalThis.location.hash = "#/1/provider-summary";
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("database is busy"));
  expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
});

test("a summary shows no links or images and waits for a sensible date range", async () => {
  const sent = fakeApi({ [SUMMARY]: () => text("# Provider Summary\n\n[see](http://bad.example) ![pic](http://bad.example/a.png) <b>x</b>") });
  openApp("#/1/provider-summary");
  expect(await screen.findByRole("heading", { name: "Provider Summary" })).toBeInTheDocument();
  expect(document.querySelector(".report a, .report img, .report b")).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("Dates"), "Choose dates");
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-02-01" } });
  await waitFor(() => expect(sent.at(-1)?.path).toContain("start=2026-02-01"));
  const before = sent.length;
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-01-01" } });
  expect(await screen.findByText("The last day is before the first.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "0202-01-01" } });
  expect(sent.length).toBe(before);
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "" } });
  await userEvent.click(screen.getByLabelText("Lab results"));
  await waitFor(() => expect(sent.at(-1)?.path).toContain("labs=false"));
});

test("a summary can be printed and downloaded", async () => {
  fakeApi({ "GET /api/people/1/emergency-snapshot": () => text("# Emergency Snapshot") });
  const print = vi.fn();
  vi.stubGlobal("print", print);
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
  let name = "";
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    name = this.download;
  });
  openApp("#/1/emergency-snapshot");
  await userEvent.click(await screen.findByRole("button", { name: "Print" }));
  await click("Download");
  expect(print).toHaveBeenCalled();
  expect(name).toBe("emergency_snapshot.md");
});

test("each choice has its own report, and an AI one keeps saying what it was about", async () => {
  const line = { name: "LDL", detail: "106 mg/dL", date: "2026-03-01", flag: "High", note: "40 lower than the first." };
  const answer = ({ body }: Sent) => {
    const { focus: chosen, use_ai } = body as { focus: string[]; use_ai: boolean };
    const focus = chosen[0];
    const groups = !use_ai && focus === "Lab results" ? [{ heading: "Flagged by the lab", lines: [line] }] : [];
    return { groups, warning: focus === "Symptoms" ? "Seek care." : null, disclaimer: "Not a diagnosis.", ai: use_ai ? ANSWER : null };
  };
  const sent = fakeApi({ [INSIGHTS]: answer });
  openApp("#/1/insights");
  expect(await screen.findByText("Nothing is recorded for this.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("checkbox", { name: "Lab results" }));
  expect(screen.getByRole("checkbox", { name: "Everything" })).not.toBeChecked();
  const [row] = await within(screen.getByRole("region", { name: "Report" })).findAllByRole("listitem");
  expect(row).toHaveTextContent("LDL106 mg/dLHighMarch 1");
  await userEvent.selectOptions(screen.getByLabelText("Dates"), "Choose dates");
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-02-01" } });
  await click("Make an AI report");
  expect(await screen.findByText("Penicillin is recorded as an allergy.")).toBeInTheDocument();
  expect(posts(sent, "insights").at(-1)?.body).toEqual({ start: "2026-02-01", end: null, focus: ["Lab results"], use_ai: true });
  await userEvent.click(screen.getByRole("checkbox", { name: "Medicines" }));
  expect(posts(sent, "insights").at(-1)?.body).toMatchObject({ focus: ["Lab results", "Medicines"] });
  await userEvent.click(screen.getByRole("checkbox", { name: "Lab results" }));
  expect(screen.queryByLabelText("Dates")).toBeNull();
  expect(posts(sent, "insights").at(-1)?.body).toEqual({ start: null, end: null, focus: ["Medicines"], use_ai: false });
  expect(screen.getByText("Lab results, from Feb 1, 2026.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("checkbox", { name: "Medicines" }));
  expect(screen.getByRole("checkbox", { name: "Everything" })).toBeChecked();
  await userEvent.click(screen.getByRole("checkbox", { name: "Symptoms" }));
  expect(await screen.findByText("Seek care.")).toBeInTheDocument();
});

test("a failed question is kept with nothing left in history, and an answer lists its records", async () => {
  let works = false;
  const sent = fakeApi({ [CHAT]: () => (works ? { ...ANSWER, left_out: 2 } : refusal(503, "The database is busy.")) });
  openApp("#/1/chat");
  const box = await screen.findByLabelText("Your question");
  expect(screen.getByRole("button", { name: "Send question" })).toBeDisabled();
  await click("What are my allergies?");
  expect(await screen.findByRole("alert")).toHaveTextContent("The database is busy.");
  expect(box).toHaveValue("What are my allergies?");
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
  works = true;
  await userEvent.type(box, "{Meta>}{Enter}{/Meta}");
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("Penicillin is recorded as an allergy.")).toBeInTheDocument();
  expect(log.getByText(/2 sentences were left out because the records do not say that/)).toBeInTheDocument();
  await userEvent.click(log.getByText("Records used (1)"));
  expect(log.getByRole("link", { name: "Penicillin" })).toHaveAttribute("href", "#/1/allergies");
  expect(posts(sent, "chat")[1]?.body).toMatchObject({ history: [] });
  expect(box).toHaveValue("");
  await click("Clear chat");
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
});

test("chat sends its last three exchanges and blocks a second send while waiting", async () => {
  let hold: Promise<void> | null = null;
  const sent = fakeApi({ [CHAT]: ANSWER });
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (request: Request) => {
    const response = await answer(request);
    await hold;
    return response;
  });
  openApp("#/1/chat");
  const box = await screen.findByLabelText("Your question");
  for (let turn = 1; turn <= 5; turn++) {
    await userEvent.type(box, `q${turn}{Control>}{Enter}{/Control}`);
    await waitFor(() => expect(box).toHaveValue(""));
  }
  expect((posts(sent, "chat")[4]?.body as { history: unknown[] } | undefined)?.history).toHaveLength(6);
  let release = () => {};
  hold = new Promise((resolve) => (release = resolve));
  await userEvent.type(box, "q6{Control>}{Enter}{/Control}{Control>}{Enter}{/Control}");
  expect(screen.getByText("Waiting for an answer")).toBeInTheDocument();
  expect(posts(sent, "chat")).toHaveLength(6);
  release();
});

test("without a model the page says how to get one and still answers", async () => {
  fakeApi({ "GET /api/ai": { ...AI, model: null, problem: "Run: ollama pull small-model." }, [CHAT]: { ...ANSWER, written_by: "app" } });
  openApp("#/1/chat");
  expect(await screen.findByText(/ollama pull small-model/)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Your question"), "allergies?{Control>}{Enter}{/Control}");
  expect(await screen.findByText(/The app wrote this answer from the records/)).toBeInTheDocument();
});

test("in the demo one click on an example question gets its answer", async () => {
  const demo = { "GET /api/health": { status: "ok", demo: true }, "GET /api/ai": { ...AI, replay: true, model: null } };
  const sent = fakeApi({ ...demo, [CHAT]: ANSWER });
  openApp("#/1/chat");
  await userEvent.click(await screen.findByRole("button", { name: "What are my allergies?" }));
  expect(await screen.findByText("Penicillin is recorded as an allergy.")).toBeInTheDocument();
  expect(posts(sent, "chat")[0]?.body).toMatchObject({ question: "What are my allergies?" });
  expect(screen.queryByLabelText("Your question")).toBeNull();
});

test("a conversation waits for its person, and is gone once the profile locks", async () => {
  let answerNow: (answer: typeof ANSWER) => void = () => {};
  let isLocked = false;
  const sam = { ...ALEX, id: 3, name: "Sam Rivera" };
  const everyone = () => [{ ...ALEX, has_password: true, ...(isLocked && { name: "Protected profile", locked: true }) }, sam];
  fakeApi({ "GET /api/people": everyone, [CHAT]: () => new Promise((resolve) => (answerNow = resolve)), "POST /api/people/1/lock": () => void (isLocked = true), "POST /api/people/1/unlock": () => void (isLocked = false) });
  openApp("#/1/chat");
  await screen.findByLabelText("Your question");
  await click("What are my allergies?");
  const go = (address: string) => (globalThis.location.hash = address);
  go("#/3/chat");
  expect(await screen.findByText(/Sam Rivera's records/)).toBeInTheDocument();
  await act(async () => answerNow(ANSWER));
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
  go("#/1/chat");
  expect(await screen.findByText(ANSWER.text)).toBeInTheDocument();
  go("#/family");
  await screen.findByRole("button", { name: "Lock now" });
  await click("Lock now");
  await screen.findByRole("listitem", { name: "Locked profile 1" });
  go("#/1/chat");
  await userEvent.type(await screen.findByLabelText("Password"), "correct horse{Enter}");
  expect(await screen.findByLabelText("Your question")).toBeInTheDocument();
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
});

test("an answer from before a lock stays gone, and does not take the place of a newer one", async () => {
  const answers: ((answer: typeof ANSWER) => void)[] = [];
  let isLocked = false;
  fakeApi({
    "GET /api/people": () => [{ ...ALEX, has_password: true, ...(isLocked && { name: "Protected profile", locked: true }) }],
    [CHAT]: () => new Promise((resolve) => answers.push(resolve)),
    "POST /api/people/1/lock": () => void (isLocked = true),
    "POST /api/people/1/unlock": () => void (isLocked = false),
  });
  openApp("#/1/chat");
  await userEvent.type(await screen.findByLabelText("Your question"), "Before the lock");
  await click("Send question");
  globalThis.location.hash = "#/family";
  await userEvent.click(await screen.findByRole("button", { name: "Lock now" }));
  await screen.findByRole("listitem", { name: "Locked profile 1" });
  globalThis.location.hash = "#/1/chat";
  await userEvent.type(await screen.findByLabelText("Password"), "correct horse{Enter}");
  await userEvent.type(await screen.findByLabelText("Your question"), "After the lock");
  await click("Send question");
  await act(async () => answers[0]?.({ ...ANSWER, text: "The old answer." }));
  expect(screen.queryByText("The old answer.")).toBeNull();
  expect(screen.getByLabelText("Your question")).toHaveValue("After the lock");
  await act(async () => answers[1]?.({ ...ANSWER, text: "The new answer." }));
  expect(await screen.findByText("The new answer.")).toBeInTheDocument();
  expect(screen.queryByText("Before the lock")).toBeNull();
});

test("a restore clears every conversation", async () => {
  fakeApi({ [CHAT]: ANSWER });
  openApp("#/1/chat");
  await screen.findByLabelText("Your question");
  await click("What are my allergies?");
  await screen.findByText(ANSWER.text);
  const other = new BroadcastChannel("people-changed");
  other.postMessage("replaced");
  await screen.findByText(/Everything was replaced from a backup in another window/);
  expect(await screen.findByRole("log")).toBeEmptyDOMElement();
  other.close();
});

test.each([
  ["Dose", ["10 mg", ".5 mg", "2 mg"], [".5 mg", "2 mg", "10 mg"]],
  ["Dose", ["10", "7,1", "6.2", "1,200", "5,6"], ["5,6", "6.2", "7,1", "10", "1,200"]],
  ["Dose", [">90", "91", "90", "<90", "89", "≤ 5"], ["≤ 5", "89", "<90", "90", ">90", "91"]],
  ["Dose", ["+2", "0", "−5", "-3"], ["−5", "-3", "0", "+2"]],
  ["Start date", ["Last spring", "2026-12-01 8:00 pm", "2026-12-01 9:00 am", "2026-12-01 10:00 am", "2025-01-01"], ["2025-01-01", "2026-12-01 9:00 am", "2026-12-01 10:00 am", "2026-12-01 8:00 pm", "Last spring"]],
])("%s sorts by what it means: %j", async (label, given, wanted) => {
  const type = { ...MEDICATIONS, fields: [...MEDICATIONS.fields, { name: "dose", label: "Dose", kind: "text", options: [], required: false, starts_today: false }] };
  const field = label === "Dose" ? "dose" : "start_date";
  fakeApi({ "GET /api/record-types": [type], "GET /api/people/1/records/medications": given.map((value, index) => ({ id: index + 1, name: value, [field]: value })) });
  openApp("#/1/medications");
  await userEvent.click(await screen.findByText(label, { selector: "button" }));
  expect([...document.querySelectorAll("tbody td:first-child")].map((cell) => cell.textContent)).toEqual(wanted);
});

test("a new profile can be locked from the start, and mismatched passwords are caught first", async () => {
  const sent = fakeApi({ "GET /api/people": [], "POST /api/people": LOCKED });
  openApp("");
  await userEvent.type(await screen.findByLabelText(/^Name/), "Carol");
  await userEvent.click(screen.getByLabelText("Protect this profile with a password"));
  await userEvent.type(screen.getByLabelText("New password"), "correct horse");
  await click("Add profile");
  expect(screen.getByLabelText("New password again")).toHaveAccessibleDescription("The two passwords do not match.");
  expect(posts(sent, "people")).toHaveLength(0);
  await userEvent.type(screen.getByLabelText("New password again"), "correct horse");
  await click("Add profile");
  await waitFor(() => expect(posts(sent, "people")[0]?.body).toEqual({ name: "Carol", password: { password: "correct horse", hint: null } }));
});

test("a column sorts every row, not only those shown, with blanks last both ways", async () => {
  const doses = ["10 mg", null, "9.5 mg", "1,200 mg", ...Array.from({ length: 100 }, () => "50 mg")];
  const type = { ...MEDICATIONS, fields: [...MEDICATIONS.fields, { name: "dose", label: "Dose", kind: "text", options: [], required: false, starts_today: false }] };
  const rows = doses.map((dose, index) => ({ id: index + 1, name: `Medicine ${index + 1}`, dose }));
  fakeApi({ "GET /api/record-types": [type], "GET /api/people/1/records/medications": rows });
  openApp("#/1/medications");
  await screen.findByRole("table");
  const names = () => [...document.querySelectorAll("tbody td:first-child")].map((cell) => cell.textContent);
  const press = (label: string) => fireEvent.click(screen.getByText(label, { selector: "button" }));
  press("Dose");
  expect(names().slice(0, 2)).toEqual(["Medicine 3", "Medicine 1"]);
  expect(screen.getByText("Dose", { selector: "button" }).closest("th")).toHaveAttribute("aria-sort", "ascending");
  press("Dose");
  expect(names()[0]).toBe("Medicine 4");
  press("Show all 104");
  expect(names().at(-1)).toBe("Medicine 2");
  press("Dose");
  expect(names()[0]).toBe("Medicine 1");
});

test("with no profiles the first screen adds one, with problems beside their field", async () => {
  fakeApi({ "GET /api/people": [], "POST /api/people": refusal(422, [{ field: "name", message: "Name is required." }]) });
  openApp("");
  expect(await screen.findByRole("heading", { name: "Welcome" })).toBeInTheDocument();
  await click("Add profile");
  await waitFor(() => expect(screen.getByLabelText(/^Name/)).toHaveAccessibleDescription("Name is required."));
});

test("editing a profile sends only what changed", async () => {
  const sent = fakeApi({ "GET /api/people": [{ ...ALEX, notes: "n", sex: "F" }], "PATCH /api/people/1": ALEX });
  openApp("#/family");
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  await userEvent.clear(screen.getByLabelText("Notes"));
  await userEvent.type(screen.getByLabelText("Emergency contact"), "Sam");
  await click("Save changes");
  expect(await screen.findByText("Changes saved.")).toBeInTheDocument();
  expect(posts(sent, "/people/1")[0]?.body).toEqual({ notes: null, emergency_contact: "Sam" });
});

test("deleting a profile names the person and asks first", async () => {
  const sent = fakeApi({ "DELETE /api/people/1": undefined });
  openApp("#/family");
  await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
  expect(screen.getByText(/Alex Rivera's profile and all of their records/)).toBeInTheDocument();
  expect(posts(sent, "people")).toHaveLength(0);
  await click("Delete Alex Rivera and all records");
  expect(await screen.findByText("Alex Rivera and all their records were deleted.")).toBeInTheDocument();
  expect(sent.filter((call) => call.path.startsWith("/api/people?")).length).toBe(1);
});

test("passwords must match, and the warning comes first", async () => {
  const sent = fakeApi({ "PUT /api/people/1/password": undefined });
  openApp("#/family");
  await userEvent.click(await screen.findByRole("button", { name: "Set password" }));
  expect(screen.getByText(/cannot be recovered. The password does not encrypt/)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("New password"), "one");
  await userEvent.type(screen.getByLabelText("New password again"), "two");
  await click("Save password and lock");
  expect(screen.getByLabelText("New password again")).toHaveAccessibleDescription("The two passwords do not match.");
  expect(posts(sent, "password")).toHaveLength(0);
  await userEvent.clear(screen.getByLabelText("New password again"));
  await userEvent.type(screen.getByLabelText("New password again"), "one");
  await click("Save password and lock");
  expect(await screen.findByText(/is now locked/)).toBeInTheDocument();
  expect(posts(sent, "password")[0]?.body).toEqual({ password: "one", hint: null });
});

test("a locked profile offers only Open", async () => {
  fakeApi({ "GET /api/people": [ALEX, LOCKED] });
  openApp("#/family");
  const row = within(await screen.findByRole("listitem", { name: "Locked profile 2" }));
  expect(row.getByRole("link", { name: "Open" })).toBeInTheDocument();
  expect(row.queryByRole("button")).toBeNull();
});

test("records can be narrowed by words, by kind and by time, and all brought back", async () => {
  const row = (id: number, name: string, status: string, start_date: string) => ({ id, name, status, start_date });
  const rows = [row(1, "Old", "Stopped", daysBefore(400)), row(2, "Recent", "Active", daysBefore(10)), row(3, "Today", "Stopped", today()), row(4, "Ahead", "Active", daysBefore(-10))];
  fakeApi({ "GET /api/people/1/records/medications": rows });
  openApp("#/1/medications");
  const shown = () => screen.getAllByRole("row").slice(1).map((item) => within(item).getAllByRole("cell")[0]?.textContent);
  const dates = await screen.findByLabelText("Dates");
  await userEvent.selectOptions(dates, "Last 30 days");
  expect(shown()).toEqual(["Recent", "Today"]);
  await userEvent.selectOptions(dates, "From today on");
  expect(shown()).toEqual(["Today", "Ahead"]);
  await userEvent.selectOptions(screen.getByLabelText("Medication status"), "Active");
  expect(shown()).toEqual(["Ahead"]);
  await click("Clear filters");
  expect(shown()).toEqual(["Old", "Recent", "Today", "Ahead"]);
  await userEvent.type(screen.getByLabelText("Search medications"), "rec");
  expect(shown()).toEqual(["Recent"]);
});

test("locked people disable every all-profile action", async () => {
  fakeApi({ "GET /api/people": [ALEX, LOCKED] });
  openApp("#/1/files");
  expect(within(await screen.findByRole("region", { name: "Export" })).getByText(/^Unlock every locked profile first/)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /for everyone/ })).toBeNull();
  for (const name of ["FHIR bundle", "JSON backup"]) {
    const group = within(screen.getByRole("group", { name }));
    expect(group.getByLabelText("Choose a file")).toBeDisabled();
  }
  expect(screen.getByRole("link", { name: "Export FHIR R5 for Alex Rivera" })).toHaveAttribute("href", "/api/people/1/export/fhir?version=R5");
  expect(within(screen.getByRole("group", { name: "Labs CSV" })).getByLabelText("Choose a file")).toBeEnabled();
});

const choose = async (title: string, name: string) => {
  const group = within(await screen.findByRole("group", { name: title }));
  await userEvent.upload(group.getByLabelText("Choose a file"), new File(["x"], name));
  return group;
};

test("zero imported never reads as success, and the file is cleared", async () => {
  fakeApi({ "POST /api/people/1/import/labs": { counts: { records: 0 }, skipped: ["Row 2: Test name is required."] } });
  openApp("#/1/files");
  const group = await choose("Labs CSV", "a.csv");
  await userEvent.click(group.getByRole("button", { name: "Import labs" }));
  expect(await group.findByRole("alert")).toHaveTextContent("Nothing was imported.");
  expect(group.getByText("Row 2: Test name is required.")).toBeInTheDocument();
  expect(group.getByRole("button", { name: "Import labs" })).toBeDisabled();
});

test("replacing everything needs its own confirmation", async () => {
  const sent = fakeApi({ "POST /api/import/backup": { counts: null, skipped: [] } });
  openApp("#/1/files");
  const group = await choose("JSON backup", "b.json");
  await userEvent.click(group.getByLabelText("Replace everything already here"));
  await userEvent.click(group.getByRole("button", { name: "Restore backup" }));
  expect(screen.getByText(/Anything not in the file is lost/)).toBeInTheDocument();
  expect(posts(sent, "import")).toHaveLength(0);
  await click("Delete everything and import");
  expect(await screen.findByText("Backup restored.")).toBeInTheDocument();
  expect(posts(sent, "import")[0]?.path).toBe("/api/import/backup?clear_existing=true");
});

test("a failed import says so and keeps the file", async () => {
  fakeApi({ "POST /api/import/fhir": refusal(422, "Nothing was imported. Bad bundle") });
  openApp("#/1/files");
  const group = await choose("FHIR bundle", "c.json");
  await userEvent.click(group.getByRole("button", { name: "Import FHIR bundle" }));
  expect(await group.findByRole("alert")).toHaveTextContent("Bad bundle");
  expect(group.getByRole("button", { name: "Import FHIR bundle" })).toBeEnabled();
});

test("the demo keeps exports and hides imports", async () => {
  fakeApi({ "GET /api/health": { status: "ok", demo: true } });
  openApp("#/1/files");
  expect(await screen.findByRole("link", { name: "Export JSON backup for everyone" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Choose a file")).toBeNull();
});

test("the result of a restore stays on screen when it replaces the open profile", async () => {
  let people = [ALEX];
  fakeApi({
    "GET /api/people": () => people,
    "POST /api/import/backup": () => {
      people = [{ ...ALEX, id: 9, name: "Sam Rivera" }];
      return { counts: null, skipped: ["One lab had no name."] };
    },
  });
  openApp("#/1/files");
  const group = await choose("JSON backup", "b.json");
  await userEvent.click(group.getByRole("button", { name: "Restore backup" }));
  expect(await screen.findByRole("link", { name: "Sam Rivera" })).toBeInTheDocument();
  expect(screen.getByText("One lab had no name.")).toBeInTheDocument();
  await click("Close this message");
  expect(screen.queryByText("One lab had no name.")).toBeNull();
});

const READ = "POST /api/people/1/read/lab-report";
const ADD = "POST /api/people/1/import/lab-report";
const REPORT = {
  patient: "RIVERA, ALEX",
  collected: "2026-03-14",
  rows: [
    { line: 2, written: "GLUCOSE 115 H 65-99 mg/dL", test_name: "GLUCOSE", result_value: "115", unit: "mg/dL", flag: "High", range: "65-99" },
    { line: 3, written: "SODIUM 140 mmol/L", test_name: "SODIUM", result_value: "140", unit: "mmol/L", flag: "", range: "" },
  ],
  unread: ["Glucose 102 95 mg/dL 70-99"],
};

async function pasteReport() {
  const area = within(await screen.findByRole("region", { name: "Read a lab report" }));
  await userEvent.type(area.getByLabelText("Or paste the text of the report"), "the whole report");
  await userEvent.click(area.getByRole("button", { name: "Read the report" }));
  return area;
}

test("a lab report shows each result beside its line and saves only what stays ticked", async () => {
  const sent = fakeApi({ [READ]: REPORT, [ADD]: { counts: { lab_results: 1 }, skipped: [], added: 1, already_there: 0, patient: "RIVERA, ALEX" } });
  openApp("#/1/files");
  const area = await pasteReport();
  expect(await area.findByText("2 results found")).toBeInTheDocument();
  expect(area.getByText("GLUCOSE 115 H 65-99 mg/dL")).toBeInTheDocument();
  expect(area.getByText("High")).toHaveClass("flag-raised");
  expect(area.getByText("Lab’s range: 65-99")).toBeInTheDocument();
  expect(area.getAllByText(/Lab’s range/)).toHaveLength(1);
  expect(area.getByText("1 line with a number, not read")).toBeInTheDocument();
  expect(area.getByLabelText("Day the sample was taken")).toHaveValue("2026-03-14");
  const sodium = area.getByRole("checkbox", { name: /SODIUM/ });
  for (const count of ["1 result", "2 results", "1 result"]) {
    await userEvent.click(sodium);
    expect(area.getByRole("button", { name: `Add ${count}` })).toBeEnabled();
  }
  await userEvent.click(area.getByRole("button", { name: "Add 1 result" }));
  expect(await area.findByText("lab results: 1")).toBeInTheDocument();
  expect(area.queryByText(/Readings from|Already here/)).toBeNull();
  expect(sent.find((call) => call.path.endsWith("import/lab-report"))?.body).toEqual({ text: "the whole report", collected: "2026-03-14", lines: [2] });
  expect(area.getByLabelText("Or paste the text of the report")).toHaveValue("");
});

test("choosing a PDF fills in its text, reads it and names the pages it could not read", async () => {
  const sent = fakeApi({
    "POST /api/people/1/read/pdf": { text: "text from the PDF", pages_not_read: [2, 4] },
    [READ]: REPORT,
    [ADD]: { counts: { lab_results: 2 }, skipped: [], added: 2, already_there: 0, patient: null },
  });
  openApp("#/1/files");
  const area = within(await screen.findByRole("region", { name: "Read a lab report" }));
  await userEvent.upload(area.getByLabelText("PDF of the report"), new File(["%PDF"], "labs.pdf", { type: "application/pdf" }));
  expect(await area.findByText("2 results found")).toBeInTheDocument();
  expect(area.getByLabelText("Or paste the text of the report")).toHaveValue("text from the PDF");
  expect(sent.find((call) => call.path === READ.slice(5))?.body).toEqual({ text: "text from the PDF" });
  expect(area.getByText(/could not be read, such as a picture or a scan: 2, 4\./)).toBeInTheDocument();
  await userEvent.click(area.getByRole("button", { name: "Add 2 results" }));
  expect(await area.findByText("lab results: 2")).toBeInTheDocument();
  expect(area.getByLabelText<HTMLInputElement>("PDF of the report").files).toHaveLength(0);
  expect(area.queryByText(/could not be read/)).toBeNull();
});

test("a PDF that cannot be read says why and leaves no earlier result to save", async () => {
  fakeApi({ [READ]: REPORT, "POST /api/people/1/read/pdf": refusal(422, "This PDF is protected.") });
  openApp("#/1/files");
  const area = await pasteReport();
  expect(await area.findByText("2 results found")).toBeInTheDocument();
  await userEvent.upload(area.getByLabelText("PDF of the report"), new File(["%PDF"], "labs.pdf", { type: "application/pdf" }));
  expect(await area.findByText(/This PDF is protected/)).toBeInTheDocument();
  expect(area.queryByText("2 results found")).toBeNull();
  expect(area.getByLabelText("Or paste the text of the report")).toHaveValue("");
});

test("a report with no day or name asks for both, and changed text has to be read again", async () => {
  fakeApi({ [READ]: { ...REPORT, patient: null, collected: null } });
  openApp("#/1/files");
  const area = await pasteReport();
  expect(await area.findByText(/does not say whose it is. Check that it belongs to Alex Rivera/)).toBeInTheDocument();
  expect(area.getByRole("button", { name: "Add 2 results" })).toBeDisabled();
  fireEvent.change(area.getByLabelText("Day the sample was taken"), { target: { value: "2026-03-14" } });
  expect(area.getByRole("button", { name: "Add 2 results" })).toBeEnabled();
  for (const box of area.getAllByRole("checkbox")) await userEvent.click(box);
  expect(area.getByRole("button", { name: "Add 0 results" })).toBeDisabled();
  await userEvent.type(area.getByLabelText("Or paste the text of the report"), ".");
  expect(area.queryByRole("checkbox")).toBeNull();
  expect(area.getByRole("button", { name: "Read the report" })).toBeEnabled();
});

test("a report that is refused or holds nothing readable says so", async () => {
  let answer: unknown = refusal(422, "This report is for Sam Field, and this profile is Alex Rivera.");
  fakeApi({ [READ]: () => answer });
  openApp("#/1/files");
  const area = await pasteReport();
  expect(await area.findByRole("alert")).toHaveTextContent("The report could not be read. This report is for Sam Field");
  answer = { ...REPORT, rows: [] };
  await userEvent.click(area.getByRole("button", { name: "Read the report" }));
  expect(await area.findByText(/No results were found in this text/)).toBeInTheDocument();
  expect(area.getByText("Glucose 102 95 mg/dL 70-99")).toBeVisible();
});

test("a hospital file says whose it is, what came in and what was already there", async () => {
  const path = "POST /api/people/1/import/health-record";
  let answer = { counts: { lab_results: 3, allergies: 0 }, skipped: ["2 vaccine(s) the source says were not given."], added: 3, already_there: 4, patient: "Alex Rivera born 1982-04-12" };
  fakeApi({ [path]: () => answer });
  openApp("#/1/files");
  const bring = async () => {
    const box = await choose("Hospital or clinic records", "summary.xml");
    await userEvent.click(box.getByRole("button", { name: "Import records" }));
    return box;
  };
  const group = await bring();
  expect(await group.findByText("The file is for Alex Rivera born 1982-04-12.")).toBeInTheDocument();
  expect(group.getByText("lab results: 3")).toBeInTheDocument();
  expect(group.queryByText(/allergies: 0/)).toBeNull();
  expect(group.getByText("Already here, so not added again: 4")).toBeInTheDocument();
  expect(group.getByText(/vaccine\(s\) the source says were not given/)).toBeInTheDocument();
  answer = { ...answer, counts: { lab_results: 0, allergies: 0 }, skipped: [], added: 0, already_there: 7 };
  await bring();
  expect(await group.findByText("Everything this app can read in the file is already here.")).toBeInTheDocument();
});
