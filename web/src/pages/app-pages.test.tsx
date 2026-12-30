import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { AI, ALEX, fakeApi, LOCKED, openApp, refusal, type Sent } from "../test-app";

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

test("an AI report needs consent, and an old report says its settings", async () => {
  const sent = fakeApi({ [INSIGHTS]: { report: "All recorded.", warning: "Fell back." } });
  openApp("#/1/insights");
  const ai = await screen.findByRole("button", { name: "Make an AI report" });
  expect(ai).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: /I understand/ })).not.toBeChecked();
  await click("Make a rule-based report");
  expect(await screen.findByText("All recorded.")).toBeInTheDocument();
  expect(posts(sent, "insights")[0]?.body).toMatchObject({ use_ai: false, consent: false });
  expect(screen.getByText("Fell back.")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Focus area"), "Lab trends");
  expect(screen.getByText("The settings above have changed since this report was made.")).toBeInTheDocument();
  expect(screen.getByText(/Focus area: General overview\./)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("checkbox", { name: /I understand/ }));
  await userEvent.click(ai);
  expect(posts(sent, "insights")[1]?.body).toMatchObject({ use_ai: true, consent: true, focus_area: "Lab trends" });
});

test("chat needs consent, and a failed question is kept with nothing left in history", async () => {
  let works = false;
  const sent = fakeApi({ [CHAT]: () => (works ? { answer: "Penicillin." } : refusal(502, "Provider timed out")) });
  openApp("#/1/chat");
  const box = await screen.findByLabelText("Your question");
  await click("What are my allergies?");
  expect(box).toHaveValue("What are my allergies?");
  await userEvent.type(box, "{Control>}{Enter}{/Control}");
  expect(posts(sent, "chat")).toHaveLength(0);
  expect(screen.getByRole("button", { name: "Send question" })).toBeDisabled();
  await userEvent.click(screen.getByRole("checkbox"));
  await click("Send question");
  expect(await screen.findByRole("alert")).toHaveTextContent("Provider timed out");
  expect(box).toHaveValue("What are my allergies?");
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
  works = true;
  await userEvent.type(box, "{Meta>}{Enter}{/Meta}");
  expect(await within(screen.getByRole("log")).findByText("Penicillin.")).toBeInTheDocument();
  expect(posts(sent, "chat")[1]?.body).toMatchObject({ history: [], consent: true });
  expect(box).toHaveValue("");
  await click("Clear chat");
  expect(screen.getByRole("log")).toBeEmptyDOMElement();
});

test("chat sends at most seven turns and blocks a second send while waiting", async () => {
  let hold: Promise<void> | null = null;
  const sent = fakeApi({ [CHAT]: { answer: "ok" } });
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (request: Request) => {
    const response = await answer(request);
    await hold;
    return response;
  });
  openApp("#/1/chat");
  const box = await screen.findByLabelText("Your question");
  await userEvent.click(screen.getByRole("checkbox"));
  for (let turn = 1; turn <= 5; turn++) {
    await userEvent.type(box, `q${turn}{Control>}{Enter}{/Control}`);
    await waitFor(() => expect(box).toHaveValue(""));
  }
  expect((posts(sent, "chat")[4]?.body as { history: unknown[] }).history).toHaveLength(7);
  let release = () => {};
  hold = new Promise((resolve) => (release = resolve));
  await userEvent.type(box, "q6{Control>}{Enter}{/Control}{Control>}{Enter}{/Control}");
  expect(screen.getByText("Waiting for an answer")).toBeInTheDocument();
  expect(posts(sent, "chat")).toHaveLength(6);
  release();
});

test("chat without a key says so and links to settings", async () => {
  fakeApi({ "GET /api/ai": { ...AI, key_configured: false } });
  openApp("#/1/chat");
  expect(await screen.findByRole("link", { name: "Open AI settings" })).toHaveAttribute("href", "#/settings");
});

test("the demo chat takes only example questions", async () => {
  fakeApi({ "GET /api/health": { status: "ok", demo: true }, "GET /api/ai": { ...AI, replay: true, key_configured: false } });
  openApp("#/1/chat");
  expect(await screen.findByLabelText("Your question")).toHaveAttribute("readonly");
  expect(screen.getByText(/answers only the example questions/)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Open AI settings" })).toBeNull();
});

test("saving a key clears the input and reads the settings again", async () => {
  let configured = false;
  const sent = fakeApi({
    "GET /api/ai": () => ({ ...AI, key_configured: configured }),
    "PUT /api/ai/key": () => {
      configured = true;
      return { ok: true, message: "Key saved." };
    },
    "POST /api/ai/test": { ok: false, message: "Rejected.", detail: "401" },
  });
  openApp("#/settings");
  const input = await screen.findByLabelText("Zhipu AI API key");
  expect(input).toHaveAttribute("type", "password");
  await userEvent.type(input, "secret{Enter}");
  expect(await screen.findByText("Configured")).toBeInTheDocument();
  expect(input).toHaveValue("");
  expect(posts(sent, "/ai/key")[0]?.body).toEqual({ api_key: "secret" });
  await click("Test the key");
  expect(await screen.findByRole("alert")).toHaveTextContent("Rejected.");
});

test("settings are read-only in the demo", async () => {
  fakeApi({ "GET /api/health": { status: "ok", demo: true } });
  openApp("#/settings");
  expect(await screen.findByText(/read-only in the demo/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Test the key" })).toBeNull();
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
