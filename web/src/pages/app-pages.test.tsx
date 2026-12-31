import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { AI, ALEX, ANSWER, fakeApi, LOCKED, openApp, refusal, type Sent } from "../test-app";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const EMPTY = {
  allergies: [],
  active_medications: [],
  latest_labs: [],
  recent_entries: [],
  upcoming_appointments: [],
  overdue_reminders: [],
  due_soon_reminders: [],
  undated_reminders: [],
  wearable_summary: [],
  conditions: [],
};
const DASHBOARD = "GET /api/people/1/dashboard";
const SUMMARY = "GET /api/people/1/provider-summary";
const CHAT = "POST /api/people/1/chat";
const INSIGHTS = "POST /api/people/1/insights";
const text = (body: string) => new Response(body, { headers: { "content-type": "text/plain" } });
const posts = (sent: Sent[], part: string) => sent.filter((call) => call.method !== "GET" && call.path.includes(part));
const click = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));

test("the dashboard shows the source's flag and marks what is overdue", async () => {
  fakeApi({
    [DASHBOARD]: {
      ...EMPTY,
      latest_labs: [{ id: 1, test_name: "A1c", result_value: null, numeric_value: 9.9, flag: "High", lab_date: "2026-01-02" }],
      overdue_reminders: [{ id: 2, title: "Flu shot", due_date: "2026-01-01", status: "Pending" }],
    },
  });
  openApp("#/1/dashboard");
  expect(await screen.findByText("High")).toHaveClass("flag-raised");
  expect(screen.getByText("9.9")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Overdue" })).toBeInTheDocument();
  expect(screen.getByText("No allergies recorded.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Latest labs" })).toHaveAttribute("href", "#/1/lab_results");
});

test("a dashboard or summary that fails never reads as none", async () => {
  fakeApi({ [DASHBOARD]: refusal(500, "broken"), [SUMMARY]: refusal(503, "The database is busy. Try again.") });
  openApp("#/1/dashboard");
  expect(await screen.findByRole("alert")).toHaveTextContent("This does not mean there are none");
  expect(screen.queryByText(/No allergies/)).toBeNull();
  globalThis.location.hash = "#/1/provider-summary";
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("database is busy"));
  expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
});

test("a summary shows no links or images and waits for a sensible date range", async () => {
  const sent = fakeApi({ [SUMMARY]: () => text("# Provider Summary\n\n[see](http://bad.example) ![pic](http://bad.example/a.png) <b>x</b>") });
  openApp("#/1/provider-summary");
  expect(await screen.findByRole("heading", { name: "Provider Summary" })).toBeInTheDocument();
  expect(document.querySelector(".report a, .report img, .report b")).toBeNull();
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2026-02-01" } });
  await waitFor(() => expect(sent.at(-1)?.path).toContain("start=2026-02-01"));
  const before = sent.length;
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2026-01-01" } });
  expect(await screen.findByText("The end date is before the start date.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "0202-01-01" } });
  expect(sent.length).toBe(before);
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "" } });
  await userEvent.click(screen.getByLabelText("Include labs"));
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

test("a report keeps the settings it was made with, and an AI one shows its records", async () => {
  const sent = fakeApi({ [INSIGHTS]: ({ body }: Sent) => ((body as { use_ai: boolean }).use_ai ? { report: "From the model.", ai: ANSWER } : { report: "All recorded.", ai: null }) });
  openApp("#/1/insights");
  await screen.findByRole("button", { name: "Make an AI report" });
  await click("Make a rule-based report");
  expect(await screen.findByText("All recorded.")).toBeInTheDocument();
  expect(posts(sent, "insights")[0]?.body).toMatchObject({ use_ai: false });
  await userEvent.selectOptions(screen.getByLabelText("Focus area"), "Lab trends");
  expect(screen.getByText("The settings above have changed since this report was made.")).toBeInTheDocument();
  expect(screen.getByText(/Focus area: General overview\./)).toBeInTheDocument();
  await click("Make an AI report");
  expect(await screen.findByText("From the model.")).toBeInTheDocument();
  expect(screen.getByText("Records used (1)")).toBeInTheDocument();
  expect(posts(sent, "insights")[1]?.body).toMatchObject({ use_ai: true, focus_area: "Lab trends" });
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

test("locked people disable every all-profile action", async () => {
  fakeApi({ "GET /api/people": [ALEX, LOCKED] });
  openApp("#/1/files");
  expect(await screen.findByRole("button", { name: "Export JSON backup for everyone" })).toBeDisabled();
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
